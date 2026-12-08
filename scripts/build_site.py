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


def resolve_tiers(tiers: list, lookup: dict):
    """Replace member names with character ids. Returns (placed_ids, errors)."""
    errors, placed = [], set()

    def resolve(name: str, lineno: int):
        c = lookup.get(fold(name)) or lookup.get(name)
        if c:
            return c
        hint = difflib.get_close_matches(fold(name), list(lookup), n=1)
        sug = f" (did you mean '{lookup[hint[0]]['name']}'?)" if hint else ""
        errors.append(f"line {lineno}: unknown character '{name}'{sug}")
        return None

    for tier in tiers:
        for team in tier["teams"]:
            slots = []
            for slot in team["slots"]:
                ids = [c["id"] for c in (resolve(n, team["line"]) for n in slot) if c]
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
    for tier in tiers:
        for team in tier["teams"]:
            if len(team["slots"]) > TEAM_SIZE:
                desc = team["name"] or ", ".join(" / ".join(names[i] for i in s) for s in team["slots"])
                errors.append(f"tier {tier['label']}: team '{desc}' has "
                              f"{len(team['slots'])} slots; teams hold {TEAM_SIZE}. Use 'A / B' for alternatives.")
    if errors:
        print("tiers.txt has problems:\n  " + "\n  ".join(errors), file=sys.stderr)
        sys.exit(1)

    used = placed
    payload_chars = {}
    for c in chars:
        if c["id"] not in used:
            continue
        art = manifest.get(str(c["id"]), {})
        payload_chars[c["id"]] = {
            "name": c["name"], "name_cn": c.get("name_cn", ""), "cn_only": c.get("cn_only", False), "patch": c.get("patch"),
            "euph": max(c.get("new_euphorias") or [], key=lambda e: e["e"], default=None),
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
    no_art = sorted(payload_chars[i]["name"] for i in placed if not payload_chars[i]["tile"])
    if no_art:
        log("No art yet for: " + ", ".join(no_art) + "  (run scripts/fetch_art.py)")
    if not afflatus_icons:
        log("No afflatus icons yet; colored dots are used instead (run scripts/fetch_art.py)")


if __name__ == "__main__":
    main()
