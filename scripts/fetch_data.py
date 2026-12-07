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
import re

from common import (
    AFFLATUS, CACHE_DIR, CHARACTERS_JSON, CN_EXTRA_FILES, DAMAGE, DATA_FILES, DATA_SOURCES, GLOBAL_LANG_URL,
    die, http_get, load_json, load_overrides, log, save_json,
)


def download_raw() -> None:
    for server, base in DATA_SOURCES.items():
        (CACHE_DIR / server).mkdir(parents=True, exist_ok=True)
        for name in DATA_FILES + (CN_EXTRA_FILES if server == "cn" else []):
            url = f"{base}/{name}"
            log(f"  fetching {url}")
            body = http_get(url)
            if body is None:
                die(f"{server}/{name} not found upstream; the repo layout may have changed")
            json.loads(body)  # fail early on bad JSON
            (CACHE_DIR / server / name).write_bytes(body)
    log(f"  fetching {GLOBAL_LANG_URL} (~20 MB)")
    body = http_get(GLOBAL_LANG_URL, timeout=120)
    if body is None:
        log("  ! English text table not found; falling back to the nameEng field")
    else:
        (CACHE_DIR / "global" / "language_en.json").write_bytes(body)


def debut_patches(pools: list, cn_chars: list) -> dict:
    """id -> (patch like "4.1", inferred?) from the earliest CN banner featuring the character.

    Characters that never had a banner (free/event units) get the patch of the character released
    just before them in the CN list, which is in release order; those are marked inferred.
    """
    def version(p):
        for pattern, field in ((r"version_(\d+)_(\d+)", "prefabPath"), (r"§(\d+)\.(\d+)", "desc"), (r"^v(\d+)a(\d+)", "banner")):
            m = re.search(pattern, str(p.get(field) or ""))
            if m:
                return int(m.group(1)), int(m.group(2))
        return None

    first: dict[int, tuple] = {}
    for p in pools or []:
        v = version(p)
        if not v:
            continue
        for seg in str(p.get("upWeight") or "").split("|"):
            for tok in seg.split("#"):
                if tok.strip().isdigit():
                    cid = int(tok)
                    if cid not in first or v < first[cid]:
                        first[cid] = v
    out, last = {}, None
    for c in cn_chars:  # release order
        cid = c["id"]
        if cid in first:
            last = first[cid]
            out[cid] = (f"{last[0]}.{last[1]}", False)
        elif last is not None:
            out[cid] = (f"{last[0]}.{last[1]}", True)
    return out


def load_english_names(chars: list) -> dict:
    """id -> name as shown in the English game client, looked up from the language table."""
    path = CACHE_DIR / "global" / "language_en.json"
    if not path.exists():
        return {}
    wanted = {c["name"]: c["id"] for c in chars if str(c.get("name", "")).startswith("language_")}
    out = {}
    for row in load_json(path) or []:
        cid = wanted.get(row.get("key"))
        if cid is not None and row.get("content"):
            out[cid] = re.sub(r"<[^>]+>", "", row["content"]).strip()  # e.g. "<i>Lady by the Lake</i>"
    return out


def is_online(c: dict | None) -> bool:
    # isOnline flags whether a character exists on that server; heroType 0
    # marks non-playable/test units.
    return bool(c) and str(c.get("isOnline")) == "1" and c.get("heroType", 1) != 0


def normalize(cn_chars: list, cn_skins: list, gl_chars: list, gl_skins: list, overrides: dict,
              en_names: dict | None = None, patches: dict | None = None) -> list:
    en_names = en_names or {}
    patches = patches or {}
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
        name = names.get(cid) or en_names.get(cid) or (g or {}).get("nameEng") or c.get("nameEng") or str(cid)
        # other spellings from the data (e.g. "Thirty-seven" for 37) still work in tiers.txt
        aliases = sorted({n for n in ((g or {}).get("nameEng"), c.get("nameEng"), en_names.get(cid)) if n and n != name})
        out.append({
            "id": cid,
            "name": name,
            "aliases": aliases,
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
            "patch": patches.get(cid, (None, False))[0],          # CN debut patch, e.g. "4.1"
            "patch_inferred": patches.get(cid, (None, False))[1],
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
    en_names = load_english_names(raw["global"]["character.json"])
    patches = debut_patches(load_json(CACHE_DIR / "cn" / "summon_pool.json", []), raw["cn"]["character.json"])
    data = normalize(raw["cn"]["character.json"], raw["cn"]["skin.json"],
                     raw["global"]["character.json"], raw["global"]["skin.json"], load_overrides(), en_names, patches)
    save_json(CHARACTERS_JSON, data)

    released = [c for c in data if c["released"]]
    cn_only = [c for c in released if c["cn_only"]]
    log(f"Saved {len(data)} characters: {len(released)} released on CN, {len(cn_only)} of them not on Global yet.")
    if cn_only:
        log("CN-only, by debut patch: " + ", ".join(
            f"{c['name']} {c['patch'] or '?'}{' (inferred)' if c.get('patch_inferred') else ''}" for c in cn_only))
    if not en_names:
        log("  (in-game English names unavailable; used the nameEng field)")
    renamed = [f"{before[c['id']]['name']} -> {c['name']}" for c in data
               if c["released"] and c["id"] in before and before[c["id"]].get("name") != c["name"]]
    if renamed:
        log("Renamed to their in-game names: " + ", ".join(renamed))
    if before:
        new = [c for c in released if not before.get(c["id"], {}).get("released")]
        if new:
            log("New on CN since last run: " + ", ".join(f"{c['name']} ({c['id']})" for c in new))
        arrived = [c for c in released if not c["cn_only"] and before.get(c["id"], {}).get("cn_only")]
        if arrived:
            log("Now on Global too: " + ", ".join(c["name"] for c in arrived))


if __name__ == "__main__":
    main()
