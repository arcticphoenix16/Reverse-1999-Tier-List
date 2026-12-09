"""Step 3: turn tiers.txt + character data + art into docs/index.html.

  python scripts/build_site.py

Tiers hold TEAMS, not single characters. tiers.txt format:

  title: Reverse: 1999 P0 Tier List

  [S | #e8573f | Clears all endgame content]
  Team name: Member, Member, Member / Alternative, Member | optional note
  Member, Member, Member                                    (name is optional)

- Members are separated by commas; "A / B" means A or B fill that slot.
- Character names match case-insensitively; ids (e.g. 3003) work too, and you
  can add spellings under "aliases" in data/overrides.json.
"""
from __future__ import annotations

import datetime as dt
import difflib
import html
import json
import re
import sys

from common import (
    ART_MANIFEST_JSON, CHARACTERS_JSON, ROOT, SITE_DIR, TIERS_TXT, die,
    load_art_sources, load_json, load_overrides, log,
)

TEMPLATE = ROOT / "scripts" / "template.html"
SECTION_RE = re.compile(r"^\[(.+)\]$")
META_RE = re.compile(r"^([a-z_]+)\s*:\s*(.*)$")
TEAM_NAME_RE = re.compile(r"^([^,/]+?):\s*(.+)$")
TEAM_SIZE = 4
DEFAULT_COLORS = ["#e8573f", "#ec8a3a", "#e2b84a", "#8fbf5a", "#4fa3a5", "#6f7fc9", "#8a6fb8", "#8b8590"]
AFFLATUS_ICON_DIR = SITE_DIR / "assets" / "afflatus"


def fold(s: str) -> str:
    return re.sub(r"[\s.\-_'’]", "", s.casefold())


def unescape_note(s: str) -> str:
    """Notes are one line in tiers.txt; "\\n" stands for a line break and "\\\\" for a backslash."""
    return re.sub(r"\\(n|\\)", lambda m: "\n" if m.group(1) == "n" else "\\", s)


def escape_note(s: str) -> str:
    lines = [" ".join(line.split()) for line in str(s or "").replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    return "\\n".join(line.replace("\\", "\\\\") for line in lines)


def parse_tiers(text: str):
    meta, tiers = {}, []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = SECTION_RE.match(line)
        if m:
            parts = [p.strip() for p in m.group(1).split("|")]
            tiers.append({
                "label": parts[0],
                "color": parts[1] if len(parts) > 1 and parts[1] else DEFAULT_COLORS[len(tiers) % len(DEFAULT_COLORS)],
                "desc": parts[2] if len(parts) > 2 else "",
                "teams": [],
            })
            continue
        if not tiers:
            m = META_RE.match(line)
            if not m:
                raise ValueError(f"tiers.txt line {lineno}: expected 'key: value' or a [Tier] header, got: {raw!r}")
            meta[m.group(1)] = m.group(2).strip()
            continue
        body, _, note = line.partition("|")
        name = ""
        m = TEAM_NAME_RE.match(body.strip())
        if m:
            name, body = m.group(1).strip(), m.group(2)
        # "-" (or nothing) between commas is an empty slot, so positions are kept: "Lucy, -, -, Aleph"
        slots = [[alt.strip() for alt in slot.split("/") if alt.strip() not in ("", "-")] for slot in body.split(",")]
        while slots and not slots[-1]:
            slots.pop()
        if not any(slots):
            raise ValueError(f"tiers.txt line {lineno}: no characters listed")
        tiers[-1]["teams"].append({"name": name, "note": unescape_note(note.strip()), "slots": slots, "line": lineno})
    return meta, tiers


def make_lookup(chars: list, overrides: dict) -> dict:
    lookup = {}
    for c in chars:
        if c.get("name_cn"):
            lookup.setdefault(fold(c["name_cn"]), c)
        for a in c.get("aliases", []):
            lookup.setdefault(fold(a), c)
    for c in chars:
        lookup[fold(c["name"])] = c
        lookup[str(c["id"])] = c
    for alias, cid in overrides.get("aliases", {}).items():
        target = next((c for c in chars if c["id"] == int(cid)), None)
        if target:
            lookup[fold(alias)] = target
    return lookup


def parse_patch(p):
    try:
        return tuple(int(x) for x in str(p).strip().split("."))
    except (TypeError, ValueError):
        return None


def ahead_of_global(patch, global_patch) -> bool:
    """True if something from CN patch `patch` hasn't reached Global yet.

    global_patch is the "global_patch" line in tiers.txt, set by hand (the datamined Global data can lag behind).
    Without it, the data's own CN-only / new-euphoria flags decide.
    """
    gp = parse_patch(global_patch)
    if not gp:
        return True
    pp = parse_patch(patch)
    return pp is None or pp > gp


EUPH_SUFFIX_RE = re.compile(r"^(.*?)\s+[Ee]([1-9])$")


def member_key(cid: int, e: int = 0) -> str:
    """A pick is a character, or a character with a specific euphoria: "3003" or "3003e2"."""
    return f"{cid}e{e}" if e else str(cid)


def split_key(key) -> tuple:
    m = re.fullmatch(r"(\d+)(?:e(\d+))?", str(key))
    return int(m.group(1)), int(m.group(2) or 0)


def resolve_tiers(tiers: list, lookup: dict):
    """Replace member names with pick keys ("3003e2"). Returns (placed_keys, errors).

    Characters with euphorias are only picked as a euphoria version: "Druvis III E2".
    A name without "E1"/"E2" for such a character means E1.
    """
    errors, placed = [], set()

    def resolve(name: str, lineno: int):
        c, e = lookup.get(fold(name)) or lookup.get(name), 0
        if not c:
            m = EUPH_SUFFIX_RE.match(name)
            if m:
                c, e = lookup.get(fold(m.group(1))) or lookup.get(m.group(1)), int(m.group(2))
        if not c:
            hint = difflib.get_close_matches(fold(name), list(lookup), n=1)
            sug = f" (did you mean '{lookup[hint[0]]['name']}'?)" if hint else ""
            errors.append(f"line {lineno}: unknown character '{name}'{sug}")
            return None
        count = len(c.get("euphorias") or [])
        if count and not e:
            e = 1
        if e and not count:
            errors.append(f"line {lineno}: {c['name']} has no euphoria (remove 'E{e}')")
            return None
        if e > count:
            errors.append(f"line {lineno}: {c['name']} only has {count} euphoria{'s' if count > 1 else ''} (got 'E{e}')")
            return None
        return member_key(c["id"], e)

    for tier in tiers:
        for team in tier["teams"]:
            slots = []
            for slot in team["slots"]:
                ids = [k for k in (resolve(n, team["line"]) for n in slot) if k]
                placed.update(ids)
                slots.append(ids)  # may be empty: keeps the slot's position
            team["slots"] = slots
            team.pop("line", None)
    return placed, errors


def main() -> None:
    chars = load_json(CHARACTERS_JSON)
    if not chars:
        die("data/characters.json missing; run scripts/fetch_data.py first")
    if not TIERS_TXT.exists():
        die("tiers.txt not found")
    manifest = load_json(ART_MANIFEST_JSON, {}) or {}
    overrides = load_overrides()
    site_cfg = load_art_sources()["site"]

    lookup = make_lookup(chars, overrides)
    try:
        meta, tiers = parse_tiers(TIERS_TXT.read_text(encoding="utf-8"))
    except ValueError as e:
        die(str(e))
    placed, errors = resolve_tiers(tiers, lookup)
    names = {c["id"]: c["name"] for c in chars}
    names = {k: names[split_key(k)[0]] + (f" E{split_key(k)[1]}" if split_key(k)[1] else "") for k in placed} | names
    for tier in tiers:
        for team in tier["teams"]:
            if len(team["slots"]) > TEAM_SIZE:
                desc = team["name"] or ", ".join(" / ".join(names[i] for i in s) for s in team["slots"])
                errors.append(f"tier {tier['label']}: team '{desc}' has "
                              f"{len(team['slots'])} slots; teams hold {TEAM_SIZE}. Use 'A / B' for alternatives.")
    if errors:
        print("tiers.txt has problems:\n  " + "\n  ".join(errors), file=sys.stderr)
        sys.exit(1)

    by_id = {c["id"]: c for c in chars}
    gp = meta.get("global_patch")   # patches up to this one are on Global: no spoiler tags for them
    payload_chars = {}
    for key in sorted(placed):
        cid, e = split_key(key)
        c = by_id[cid]
        art = manifest.get(str(cid), {})
        eu = next((x for x in c.get("euphorias") or [] if x["e"] == e), None)
        payload_chars[key] = {
            "name": c["name"], "cn_only": c.get("cn_only", False) and ahead_of_global(c.get("patch"), gp), "patch": c.get("patch"),
            "e": e,                                               # euphoria picked (0 = character has none)
            "e_new": bool(eu and eu["new"] and ahead_of_global(eu["patch"], gp)),
            "e_patch": eu["patch"] if eu and eu["new"] and ahead_of_global(eu["patch"], gp) else None,
            "stars": c["stars"], "afflatus": c["afflatus"], "damage": c["damage"],
            "tile": art.get(site_cfg["tile"]),
            "alt": art.get(site_cfg["alt"]) if site_cfg["alt"] else None,
        }

    afflatus_icons = {p.stem: p.relative_to(SITE_DIR).as_posix() for p in sorted(AFFLATUS_ICON_DIR.glob("*.png"))}

    payload = {
        "title": meta.get("title", "Reverse: 1999 P0 Tier List"),
        "updated": meta.get("updated") or dt.date.today().isoformat(),
        "patch": meta.get("patch", ""),
        "has_alt": bool(site_cfg["alt"]),
        "team_size": TEAM_SIZE,
        "blackout_cn": meta.get("blackout_cn", "no").lower() in ("yes", "true", "1"),
        "afflatus_icons": afflatus_icons,
        "tiers": tiers,
        "chars": payload_chars,
    }
    data_js = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = (TEMPLATE.read_text(encoding="utf-8")
            .replace("__TITLE__", html.escape(payload["title"]))
            .replace("__DATA__", data_js))

    SITE_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DIR / "index.html").write_text(page, encoding="utf-8", newline="\n")
    (SITE_DIR / ".nojekyll").touch()

    n_teams = sum(len(t["teams"]) for t in tiers)
    log(f"Built docs/index.html: {len(tiers)} tiers, {n_teams} teams, {len(placed)} characters used"
        + ".")
    no_art = sorted({payload_chars[i]["name"] for i in placed if not payload_chars[i]["tile"]})
    if no_art:
        log("No art yet for: " + ", ".join(no_art) + "  (run scripts/fetch_art.py)")
    if not afflatus_icons:
        log("No afflatus icons yet; colored dots are used instead (run scripts/fetch_art.py)")


if __name__ == "__main__":
    main()
