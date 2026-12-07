"""Step 3: turn tiers.txt + character data + art into docs/index.html.

  python scripts/build_site.py

tiers.txt format (see the file itself for a full example):

  title: Reverse: 1999 Tier List
  subtitle: Global, Version 3.2
  show_unranked: yes

  [S+ | #e8573f | Carries any team]
  Lucy
  Aleph | optional note shown on hover

Names match case-insensitively; character ids work too, and you can add
spellings under "aliases" in data/overrides.json.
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
DEFAULT_COLORS = ["#e8573f", "#ec8a3a", "#e2b84a", "#8fbf5a", "#4fa3a5", "#6f7fc9", "#8a6fb8", "#8b8590"]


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
                "entries": [],
            })
            continue
        if not tiers:
            m = META_RE.match(line)
            if not m:
                die(f"tiers.txt line {lineno}: expected 'key: value' or a [Tier] header, got: {raw!r}")
            meta[m.group(1)] = m.group(2).strip()
            continue
        name, _, note = line.partition("|")
        tiers[-1]["entries"].append({"name": name.strip(), "note": note.strip(), "line": lineno})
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

    meta, tiers = parse_tiers(TIERS_TXT.read_text(encoding="utf-8"))
    errors, placed = [], {}
    for tier in tiers:
        resolved = []
        for e in tier["entries"]:
            c = lookup.get(fold(e["name"])) or lookup.get(e["name"])
            if not c:
                hint = difflib.get_close_matches(fold(e["name"]), list(lookup), n=1)
                sug = f" (did you mean '{lookup[hint[0]]['name']}'?)" if hint else ""
                errors.append(f"line {e['line']}: unknown character '{e['name']}'{sug}")
                continue
            if c["id"] in placed:
                log(f"warning: line {e['line']}: {c['name']} is already in tier {placed[c['id']]}; keeping both")
            placed[c["id"]] = tier["label"]
            resolved.append({"id": c["id"], "note": e["note"]})
        tier["entries"] = resolved
    if errors:
        print("tiers.txt has problems:\n  " + "\n  ".join(errors), file=sys.stderr)
        sys.exit(1)

    released = [c for c in chars if c["released"]]
    unranked = [c["id"] for c in sorted(released, key=lambda c: (-c["stars"], c["name"])) if c["id"] not in placed]
    show_unranked = meta.get("show_unranked", "yes").lower() in ("yes", "true", "1")

    used = set(placed) | (set(unranked) if show_unranked else set())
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

    payload = {
        "title": meta.get("title", "Reverse: 1999 Tier List"),
        "subtitle": meta.get("subtitle", ""),
        "intro": meta.get("intro", ""),
        "updated": meta.get("updated") or dt.date.today().isoformat(),
        "has_alt": bool(site_cfg["alt"]),
        "tiers": [{k: t[k] for k in ("label", "color", "desc", "entries")} for t in tiers],
        "unranked": unranked if show_unranked else [],
        "chars": payload_chars,
    }
    data_js = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = (TEMPLATE.read_text(encoding="utf-8")
            .replace("__TITLE__", html.escape(payload["title"]))
            .replace("__DATA__", data_js))

    SITE_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DIR / "index.html").write_text(page, encoding="utf-8", newline="\n")
    (SITE_DIR / ".nojekyll").touch()

    no_art = [payload_chars[i]["name"] for i in placed if not payload_chars[i]["tile"]]
    log(f"Built docs/index.html: {len(tiers)} tiers, {len(placed)} ranked, {len(unranked)} unranked.")
    if no_art:
        log("No icon yet for: " + ", ".join(no_art) + "  (run scripts/fetch_art.py)")


if __name__ == "__main__":
    main()
