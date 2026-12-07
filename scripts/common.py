"""Shared paths, source URLs and helpers for the R1999 tier list pipeline.

Standard library only, so it runs anywhere Python 3.9+ is installed.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / "cache" / "raw"          # raw upstream JSON (gitignored)
SITE_DIR = ROOT / "docs"                    # GitHub Pages serves this folder
ASSET_DIR = SITE_DIR / "assets" / "art"
MANUAL_ART_DIR = ROOT / "art" / "manual"    # hand-picked files (e.g. saved from UTTU)

CHARACTERS_JSON = DATA_DIR / "characters.json"
OVERRIDES_JSON = DATA_DIR / "overrides.json"
ART_MANIFEST_JSON = DATA_DIR / "art_manifest.json"
TIERS_TXT = ROOT / "tiers.txt"

# --- Upstream sources -------------------------------------------------------
# Character data. CN is the primary server (characters, skins, release status);
# Global supplies official English names and tells which characters are CN-only.
DATA_SOURCES = {
    "cn": "https://raw.githubusercontent.com/St-Pavlov-Foundation/re1999-data/main/data/json",
    "global": "https://raw.githubusercontent.com/St-Pavlov-Foundation/re1999-data-global/main/data/json",
}
DATA_FILES = ["character.json", "skin.json"]
# CN banner table: each banner records its patch (prefabPath "version_4_1/...") and its featured characters,
# which gives every character's debut patch.
CN_EXTRA_FILES = ["summon_pool.json"]
# Euphoria ("destiny") tables, compared between servers to find euphorias Global doesn't have yet.
DESTINY_FILE = "character_destiny.json"
EUPHORIA_PATCHES_JSON = DATA_DIR / "euphoria_patches.json"   # facet id -> CN patch (cached, committed)
CN_REPO = "St-Pavlov-Foundation/re1999-data"
# The game's English text (Global client). Character names in character.json are keys into it;
# this is the name shown in game ("37", "J"), which can differ from the nameEng field ("Thirty-seven", "Joe").
GLOBAL_LANG_URL = (
    "https://raw.githubusercontent.com/St-Pavlov-Foundation/re1999-data-global/main/data/configs/language/language_en.json"
)

# Which art to grab is configured in art_sources.json at the repo root.
ART_SOURCES_JSON = ROOT / "art_sources.json"

AFFLATUS = {1: "Mineral", 2: "Star", 3: "Plant", 4: "Beast", 5: "Spirit", 6: "Intellect"}
DAMAGE = {1: "Reality", 2: "Mental"}

USER_AGENT = "r1999-tierlist-pipeline/1.0 (+fan project; art (c) Bluepoch)"


def http_get(url: str, retries: int = 3, timeout: int = 30, headers: dict | None = None) -> bytes | None:
    """GET a URL. Returns None on 404, raises after repeated other failures."""
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            last_err = e
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def load_overrides() -> dict:
    o = load_json(OVERRIDES_JSON, {}) or {}
    o.setdefault("exclude_ids", [])
    o.setdefault("include_ids", [])
    o.setdefault("display_names", {})
    o.setdefault("skin", {})
    o.setdefault("manual_art", {})
    return o


def load_art_sources() -> dict:
    cfg = load_json(ART_SOURCES_JSON)
    if not cfg or not cfg.get("kinds"):
        die("art_sources.json is missing or has no 'kinds'")
    cfg.setdefault("bases", {})
    cfg.setdefault("site", {})
    kinds = list(cfg["kinds"])
    cfg["site"].setdefault("tile", kinds[0])
    cfg["site"].setdefault("alt", kinds[1] if len(kinds) > 1 else None)
    return cfg


def log(msg: str) -> None:
    print(msg, flush=True)


def die(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)
