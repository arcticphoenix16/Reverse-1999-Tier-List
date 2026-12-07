"""Step 3: turn tiers.txt + character data + art into docs/index.html.

  python scripts/build_site.py

Tiers hold TEAMS, not single characters. tiers.txt format:

  title: Reverse: 1999 Team Tier List
  subtitle: Global, Version 3.2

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
DEFAULT_COLORS = ["#e8573f", "#ec8a3a", "#e2b84a", "#8fbf5a", "#4fa3a5", "#6f7fc9", "#8a6fb8", "#8b8590"]
AFFLATUS_ICON_DIR = SITE_DIR / "assets" / "afflatus"


def fold(s: str) -> str:
    return re.sub(r"[\s.\-_'’]", "", s.casefold())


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
                die(f"tiers.txt line {lineno}: expected 'key: value' or a [Tier] header, got: {raw!r}")
            meta[m.group(1)] = m.group(2).strip()
            continue
        body, _, note = line.partition("|")
        name = ""
        m = TEAM_NAME_RE.match(body.strip())
        if m:
            name, body = m.group(1).strip(), m.group(2)
        slots = [[alt.strip() for alt in slot.split("/") if alt.strip()] for slot in body.split(",")]
        slots = [s for s in slots if s]
        if not slots:
            die(f"tiers.txt line {lineno}: no characters listed")
        tiers[-1]["teams"].append({"name": name, "note": note.strip(), "slots": slots, "line": lineno})
    return meta, tiers


def main() -> None:
    chars = load_json(CHARACTERS_JSON)
    if not chars:
        die("data/characters.json missing; run scripts/fetch_data.py first")
    if not TIERS_TXT.exists():
        die("tiers.txt not found")
    manifest = load_json(ART_MANIFEST_JSON, {}) or {}
    overrides = load_overrides()
    site_cfg = load_art_sources()["site"]

    lookup = {}
    for c in chars:
        lookup[fold(c["name"])] = c
        lookup[str(c["id"])] = c
    for alias, cid in overrides.get("aliases", {}).items():
        target = next((c for c in chars if c["id"] == int(cid)), None)
        if target:
            lookup[fold(alias)] = target

    def resolve(name: str, lineno: int, errors: list):
        c = lookup.get(fold(name)) or lookup.get(name)
        if c:
            return c
        hint = difflib.get_close_matches(fold(name), list(lookup), n=1)
        sug = f" (did you mean '{lookup[hint[0]]['name']}'?)" if hint else ""
        errors.append(f"line {lineno}: unknown character '{name}'{sug}")
        return None

    meta, tiers = parse_tiers(TIERS_TXT.read_text(encoding="utf-8"))
    errors, placed = [], set()
    for tier in tiers:
        for team in tier["teams"]:
            slots = []
            for slot in team["slots"]:
                ids = [c["id"] for c in (resolve(n, team["line"], errors) for n in slot) if c]
                placed.update(ids)
                if ids:
                    slots.append(ids)
            team["slots"] = slots
            del team["line"]
    if errors:
        print("tiers.txt has problems:\n  " + "\n  ".join(errors), file=sys.stderr)
        sys.exit(1)

    released = [c for c in chars if c["released"]]
    show_unranked = meta.get("show_unranked", "no").lower() in ("yes", "true", "1")
    unranked = [c["id"] for c in sorted(released, key=lambda c: (-c["stars"], c["name"]))
                if c["id"] not in placed] if show_unranked else []

    used = placed | set(unranked)
    payload_chars = {}
    for c in chars:
        if c["id"] not in used:
            continue
        art = manifest.get(str(c["id"]), {})
        payload_chars[c["id"]] = {
            "name": c["name"], "stars": c["stars"], "afflatus": c["afflatus"], "damage": c["damage"],
            "tile": art.get(site_cfg["tile"]),
            "alt": art.get(site_cfg["alt"]) if site_cfg["alt"] else None,
        }

    afflatus_icons = {p.stem: p.relative_to(SITE_DIR).as_posix() for p in sorted(AFFLATUS_ICON_DIR.glob("*.png"))}

    payload = {
        "title": meta.get("title", "Reverse: 1999 Team Tier List"),
        "subtitle": meta.get("subtitle", ""),
        "intro": meta.get("intro", ""),
        "updated": meta.get("updated") or dt.date.today().isoformat(),
        "has_alt": bool(site_cfg["alt"]),
        "afflatus_icons": afflatus_icons,
        "tiers": tiers,
        "unranked": unranked,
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
        + (f", {len(unranked)} unplaced shown" if show_unranked else "") + ".")
    no_art = sorted(payload_chars[i]["name"] for i in placed if not payload_chars[i]["tile"])
    if no_art:
        log("No art yet for: " + ", ".join(no_art) + "  (run scripts/fetch_art.py)")
    if not afflatus_icons:
        log("No afflatus icons yet; colored dots are used instead (run scripts/fetch_art.py)")


if __name__ == "__main__":
    main()
