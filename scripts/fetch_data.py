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
import os
import re

from common import (
    AFFLATUS, CACHE_DIR, CHARACTERS_JSON, CN_EXTRA_FILES, CN_REPO, DAMAGE, DATA_FILES, DATA_SOURCES, DESTINY_FILE,
    EUPHORIA_PATCHES_JSON, GLOBAL_LANG_URL,
    die, http_get, load_json, load_overrides, log, save_json,
)


def download_raw() -> None:
    for server, base in DATA_SOURCES.items():
        (CACHE_DIR / server).mkdir(parents=True, exist_ok=True)
        for name in DATA_FILES + [DESTINY_FILE] + (CN_EXTRA_FILES if server == "cn" else []):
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


def newest_banner_patch(pools: list) -> str | None:
    best = None
    for p in pools or []:
        m = re.search(r"version_(\d+)_(\d+)", str(p.get("prefabPath") or ""))
        if m:
            v = (int(m.group(1)), int(m.group(2)))
            best = v if best is None or v > best else best
    return f"{best[0]}.{best[1]}" if best else None


def euphoria_patches(new_facets: set, offline: bool) -> dict:
    """facet id (str) -> CN patch the euphoria arrived in.

    The euphoria tables have no patch field, so this walks the CN data repo's history: find the oldest
    data update that already has the euphoria, then take the newest banner patch in that same snapshot.
    Results are cached in data/euphoria_patches.json, so each euphoria is only looked up once.
    """
    cache = load_json(EUPHORIA_PATCHES_JSON, {}) or {}
    todo = sorted(f for f in new_facets if f not in cache)
    if todo and not offline:
        api = f"https://api.github.com/repos/{CN_REPO}/commits?path=data/json/{DESTINY_FILE}&per_page=60"
        headers = {"Accept": "application/vnd.github+json"}
        if os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
        try:
            commits = [c["sha"] for c in json.loads(http_get(api, headers=headers) or b"[]")]  # newest first
        except Exception as e:  # noqa: BLE001
            log(f"  ! could not read the data repo history ({e}); new euphorias shown without a patch")
            commits = []
        raw = f"https://raw.githubusercontent.com/{CN_REPO}"
        facets_at, patch_at = {}, {}
        for sha in commits:
            body = http_get(f"{raw}/{sha}/data/json/{DESTINY_FILE}")
            facets_at[sha] = {f for row in json.loads(body or b"[]") for f in str(row.get("facetsId", "")).split("#") if f}
        for f in todo:
            present = [sha for sha in commits if f in facets_at.get(sha, set())]
            if not present:
                continue
            oldest = present[-1]  # commits are newest first; history is contiguous for an added euphoria
            if oldest not in patch_at:
                pools = json.loads(http_get(f"{raw}/{oldest}/data/json/summon_pool.json") or b"[]")
                patch_at[oldest] = newest_banner_patch(pools)
            if patch_at[oldest]:
                cache[f] = patch_at[oldest]
        save_json(EUPHORIA_PATCHES_JSON, dict(sorted(cache.items())))
    return cache


def all_euphorias(cn_destiny: list, gl_destiny: list, offline: bool) -> dict:
    """character id -> [{"e": 1, "new": bool, "patch": "4.1"|None}, ...] for every euphoria on CN.

    "new" marks euphorias Global doesn't have yet; only those get a patch.
    """
    facets = lambda rows: {(row["heroId"], f) for row in rows or [] for f in str(row.get("facetsId", "")).split("#") if f}
    gl = {f for _h, f in facets(gl_destiny)}
    cn = sorted(facets(cn_destiny))
    new = {f for _h, f in cn if f not in gl}
    patches = euphoria_patches(new, offline) if new else {}
    out: dict[int, list] = {}
    for h, f in cn:
        out.setdefault(h, []).append({"e": int(f) % 100, "new": f in new, "patch": patches.get(f) if f in new else None})
    for lst in out.values():
        lst.sort(key=lambda x: x["e"])  # 306601 -> E1, 304102 -> E2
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


def extra_characters(data: list, overrides: dict) -> list:
    """Hand-added entries that aren't characters in the game data but act as main carries,
    e.g. the Plant and Star variants of Impromptu Incantation. Defined in data/overrides.json "extra_characters";
    their art comes from "manual_art" (art/manual/)."""
    top = max((c["order"] for c in data if c.get("order") is not None), default=0)
    out = []
    for i, x in enumerate(overrides.get("extra_characters", [])):
        out.append({
            "id": int(x["id"]), "name": x["name"], "aliases": x.get("aliases", []), "name_cn": x.get("name_cn", ""),
            "stars": int(x.get("stars", 6)), "afflatus": x.get("afflatus", "Special"), "damage": x.get("damage", "?"),
            "order": top + 1 + i, "default_skin": None, "skins": [], "released": True, "released_global": True,
            "cn_only": False, "patch": x.get("patch"), "patch_inferred": False, "euphorias": [], "extra": True,
            "placeholder": bool(x.get("placeholder")),   # stands for "anyone fitting", e.g. Any Sustain
        })
    return out


def normalize(cn_chars: list, cn_skins: list, gl_chars: list, gl_skins: list, overrides: dict,
              en_names: dict | None = None, patches: dict | None = None, euphorias: dict | None = None) -> list:
    en_names = en_names or {}
    euphorias = euphorias or {}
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
            "euphorias": euphorias.get(cid, []),                    # every euphoria on CN; "new" = not on Global yet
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
    euphorias = all_euphorias(load_json(CACHE_DIR / "cn" / DESTINY_FILE, []), load_json(CACHE_DIR / "global" / DESTINY_FILE, []),
                              args.offline)
    data = normalize(raw["cn"]["character.json"], raw["cn"]["skin.json"],
                     raw["global"]["character.json"], raw["global"]["skin.json"], load_overrides(), en_names, patches, euphorias)
    data += extra_characters(data, load_overrides())
    save_json(CHARACTERS_JSON, data)

    released = [c for c in data if c["released"]]
    cn_only = [c for c in released if c["cn_only"]]
    log(f"Saved {len(data)} characters: {len(released)} released on CN, {len(cn_only)} of them not on Global yet.")
    if cn_only:
        log("CN-only, by debut patch: " + ", ".join(
            f"{c['name']} {c['patch'] or '?'}{' (inferred)' if c.get('patch_inferred') else ''}" for c in cn_only))
    euph = [f"{c['name']} E{e['e']} {e['patch'] or '?'}" for c in released for e in c["euphorias"] if e["new"]]
    if euph:
        log("Euphorias on CN, not on Global yet: " + ", ".join(euph))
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
