"""Step 1: pull character + skin data from re1999-data-global and normalize it.

Writes data/characters.json (committed, small) and prints which characters are
new since the last run, so you know who still needs a tier.

  python scripts/fetch_data.py            # download fresh data
  python scripts/fetch_data.py --offline  # re-normalize from cache/raw only
"""
from __future__ import annotations

import argparse
import json

from common import (
    AFFLATUS, CACHE_DIR, CHARACTERS_JSON, DAMAGE, GLOBAL_DATA_FILES, GLOBAL_DATA_RAW,
    die, http_get, load_json, load_overrides, log, save_json,
)


def download_raw() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for name in GLOBAL_DATA_FILES:
        url = f"{GLOBAL_DATA_RAW}/{name}"
        log(f"  fetching {url}")
        body = http_get(url)
        if body is None:
            die(f"{name} not found upstream; the repo layout may have changed")
        json.loads(body)  # fail early on bad JSON
        (CACHE_DIR / name).write_bytes(body)


def normalize(characters: list, skins: list, overrides: dict) -> list:
    exclude = {int(i) for i in overrides["exclude_ids"]}
    include = {int(i) for i in overrides["include_ids"]}
    names = {int(k): v for k, v in overrides["display_names"].items()}

    skins_by_char: dict[int, list] = {}
    for s in skins:
        skins_by_char.setdefault(s["characterId"], []).append({
            "id": s["id"],
            "name": s.get("characterSkinNameEng") or ("Default" if s["id"] % 100 == 1 else str(s["id"])),
        })

    out = []
    for c in characters:
        cid = c["id"]
        # isOnline flags whether the character exists on the server; heroType 0
        # marks non-playable/test units (e.g. Machine D III).
        released = str(c.get("isOnline")) == "1" and c.get("heroType", 1) != 0
        if cid in exclude:
            released = False
        if cid in include:
            released = True
        out.append({
            "id": cid,
            "name": names.get(cid, c.get("nameEng") or str(cid)),
            "stars": int(c.get("rare", 0)) + 1,          # rare 5 -> 6 stars
            "afflatus": AFFLATUS.get(c.get("career"), "Special"),
            "damage": DAMAGE.get(c.get("dmgType"), "?"),
            "default_skin": c.get("skinId"),
            "skins": sorted(skins_by_char.get(cid, []), key=lambda s: s["id"]),
            "released": released,
        })
    out.sort(key=lambda c: c["id"])
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="use cache/raw instead of downloading")
    args = ap.parse_args()

    if not args.offline:
        log("Downloading data from re1999-data-global ...")
        download_raw()

    characters = load_json(CACHE_DIR / "character.json")
    skins = load_json(CACHE_DIR / "skin.json")
    if characters is None or skins is None:
        die("no cached data; run without --offline first")

    previous = {c["id"] for c in (load_json(CHARACTERS_JSON, []) or []) if c["released"]}
    data = normalize(characters, skins, load_overrides())
    save_json(CHARACTERS_JSON, data)

    released = [c for c in data if c["released"]]
    log(f"Saved {len(data)} characters ({len(released)} released) -> {CHARACTERS_JSON.name}")
    new = [c for c in released if c["id"] not in previous]
    if previous and new:
        log("New since last run: " + ", ".join(f"{c['name']} ({c['id']})" for c in new))


if __name__ == "__main__":
    main()
