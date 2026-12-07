"""Step 1: pull character + skin data for CN and Global and merge it.

CN (St-Pavlov-Foundation/re1999-data) is the primary server: it decides which
characters exist, their rarity/afflatus/skins and whether they're released.
Global (St-Pavlov-Foundation/re1999-data-global) supplies the official English
name where one exists and tells which characters are still CN-only.

Writes data/characters.json and prints what's new since the last run.

  python scripts/fetch_data.py            # download fresh data
  python scripts/fetch_data.py --offline  # re-merge from cache/raw only
"""
from __future__ import annotations

import argparse
import json

from common import (
    AFFLATUS, CACHE_DIR, CHARACTERS_JSON, DAMAGE, DATA_FILES, DATA_SOURCES,
    die, http_get, load_json, load_overrides, log, save_json,
)


def download_raw() -> None:
    for server, base in DATA_SOURCES.items():
        (CACHE_DIR / server).mkdir(parents=True, exist_ok=True)
        for name in DATA_FILES:
            url = f"{base}/{name}"
            log(f"  fetching {url}")
            body = http_get(url)
            if body is None:
                die(f"{server}/{name} not found upstream; the repo layout may have changed")
            json.loads(body)  # fail early on bad JSON
            (CACHE_DIR / server / name).write_bytes(body)


def is_online(c: dict | None) -> bool:
    # isOnline flags whether a character exists on that server; heroType 0
    # marks non-playable/test units.
    return bool(c) and str(c.get("isOnline")) == "1" and c.get("heroType", 1) != 0


def normalize(cn_chars: list, cn_skins: list, gl_chars: list, gl_skins: list, overrides: dict) -> list:
    exclude = {int(i) for i in overrides["exclude_ids"]}
    include = {int(i) for i in overrides["include_ids"]}
    names = {int(k): v for k, v in overrides["display_names"].items()}
    cn = {c["id"]: c for c in cn_chars}
    # CN's character.json lists characters in the order they were added to the game,
    # which tracks release order. Keep that position so newest can be shown first.
    cn_order = {c["id"]: i for i, c in enumerate(cn_chars)}
    gl = {c["id"]: c for c in gl_chars}

    skins_by_char: dict[int, dict] = {}
    for s in gl_skins + cn_skins:  # CN last so it wins
        skins_by_char.setdefault(s["characterId"], {})[s["id"]] = {
            "id": s["id"],
            "name": s.get("characterSkinNameEng") or ("Default" if s["id"] % 100 == 1 else str(s["id"])),
        }

    out = []
    for cid in sorted(set(cn) | set(gl)):
        c = cn.get(cid) or gl[cid]
        g = gl.get(cid)
        released = is_online(cn.get(cid))
        if cid in exclude:
            released = False
        if cid in include:
            released = True
        released_global = is_online(g)
        cn_name = cn[cid].get("name") if cid in cn else ""
        out.append({
            "id": cid,
            "name": names.get(cid) or (g or {}).get("nameEng") or c.get("nameEng") or str(cid),
            "name_cn": cn_name if cn_name and not str(cn_name).startswith("language_") else "",
            "stars": int(c.get("rare", 0)) + 1,          # rare 5 -> 6 stars
            "afflatus": AFFLATUS.get(c.get("career"), "Special"),
            "damage": DAMAGE.get(c.get("dmgType"), "?"),
            "order": cn_order.get(cid),                  # position in CN data (higher = newer); None if not on CN
            "default_skin": c.get("skinId"),
            "skins": sorted(skins_by_char.get(cid, {}).values(), key=lambda s: s["id"]),
            "released": released,                        # on CN
            "released_global": released_global,
            "cn_only": released and not released_global,
        })
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="use cache/raw instead of downloading")
    args = ap.parse_args()

    if not args.offline:
        log("Downloading CN and Global data from St-Pavlov-Foundation ...")
        download_raw()

    raw = {s: {f: load_json(CACHE_DIR / s / f) for f in DATA_FILES} for s in DATA_SOURCES}
    if any(v is None for files in raw.values() for v in files.values()):
        die("cached data incomplete; run without --offline first")

    before = {c["id"]: c for c in (load_json(CHARACTERS_JSON, []) or [])}
    data = normalize(raw["cn"]["character.json"], raw["cn"]["skin.json"],
                     raw["global"]["character.json"], raw["global"]["skin.json"], load_overrides())
    save_json(CHARACTERS_JSON, data)

    released = [c for c in data if c["released"]]
    cn_only = [c for c in released if c["cn_only"]]
    log(f"Saved {len(data)} characters: {len(released)} released on CN, {len(cn_only)} of them not on Global yet.")
    if before:
        new = [c for c in released if not before.get(c["id"], {}).get("released")]
        if new:
            log("New on CN since last run: " + ", ".join(f"{c['name']} ({c['id']})" for c in new))
        arrived = [c for c in released if not c["cn_only"] and before.get(c["id"], {}).get("cn_only")]
        if arrived:
            log("Now on Global too: " + ", ".join(c["name"] for c in arrived))


if __name__ == "__main__":
    main()
