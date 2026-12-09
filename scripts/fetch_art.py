"""Step 2: grab the specific art the site uses for each character.

What gets grabbed is defined in art_sources.json (art "kinds", each a list of
URL templates tried in order). For every released character and every kind:
  1. a file listed in data/overrides.json "manual_art" wins;
  2. otherwise each template is tried with the character's chosen skin
     (overrides.json "skin", else the default skin), then with the default
     skin if the chosen one isn't found anywhere.
A template may also start with "local:" to point at a file in this repo,
e.g. "local:art/manual/{char_id}_icon.png", handy for gaps filled by hand.
Files already on disk are skipped, so re-runs only fetch what's new.
Writes data/art_manifest.json, which the site builder reads.

  python scripts/fetch_art.py                      # everything that's missing
  python scripts/fetch_art.py --only "Lucy,3003"   # specific characters
  python scripts/fetch_art.py --kinds icon         # specific kinds
  python scripts/fetch_art.py --force              # re-download
  python scripts/fetch_art.py --dry-run            # print what it would try
"""
from __future__ import annotations

import argparse
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import PurePosixPath
from urllib.parse import urlparse

from common import (
    ART_MANIFEST_JSON, ASSET_DIR, CHARACTERS_JSON, MANUAL_ART_DIR, ROOT, SITE_DIR,
    die, http_get, load_art_sources, load_json, load_overrides, log, save_json,
)


def rel(path) -> str:
    return path.relative_to(SITE_DIR).as_posix()


def fill(template: str, bases: dict, **ids) -> str:
    return template.format(**bases, **ids)


def ext_of(url: str, spec: dict) -> str:
    if spec.get("ext"):
        return "." + spec["ext"].lstrip(".")
    suffix = PurePosixPath(urlparse(url).path).suffix.lower()
    return suffix or ".png"


def resolve_one(char: dict, kind: str, cfg: dict, overrides: dict, force: bool, dry: bool):
    """Return (path relative to docs/ or None, source description)."""
    cid = str(char["id"])
    spec = cfg["kinds"][kind]
    out_dir = ASSET_DIR / kind

    manual = overrides["manual_art"].get(cid, {}).get(kind)
    if manual:
        src = MANUAL_ART_DIR / manual
        if not src.exists():
            return None, f"manual file missing: art/manual/{manual}"
        dest = out_dir / f"manual_{cid}{src.suffix.lower()}"
        if not dry:
            out_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        return rel(dest), "manual"

    if char.get("extra"):   # hand-added entry (data/overrides.json extra_characters): manual art only
        return None, f"no art yet: add a file to art/manual/ and map it under manual_art \"{cid}\""
    default = int(char["default_skin"])
    wanted = int(overrides["skin"].get(cid, default))
    skins = [wanted] + ([default] if wanted != default else [])
    tried = []
    for skin_id in skins:
        for tpl in spec["sources"]:
            target = fill(tpl, cfg["bases"], skin_id=skin_id, char_id=cid)
            dest = out_dir / f"{skin_id}{ext_of(target, spec)}"
            if dest.exists() and not force:
                return rel(dest), "cached"
            if dry:
                tried.append(target)
                continue
            if target.startswith("local:"):
                src = ROOT / target[len("local:"):]
                body = src.read_bytes() if src.exists() else None
            else:
                body = http_get(target)
            if body:
                out_dir.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(body)
                note = "" if skin_id == wanted else f" (fell back to default skin {skin_id})"
                return rel(dest), target + note
            tried.append(target)
    if dry:
        return None, "would try: " + "  |  ".join(tried)
    return None, "not found at: " + "  |  ".join(tried)


AFFLATUS_DIR = SITE_DIR / "assets" / "afflatus"


def fetch_afflatus_icons(cfg: dict, force: bool) -> None:
    spec = cfg.get("afflatus_icons")
    if not spec or not spec.get("boxes"):
        return
    boxes = spec["boxes"]
    todo = {k: v for k, v in boxes.items() if force or not (AFFLATUS_DIR / f"{k}.png").exists()}
    if not todo:
        return
    url = fill(spec["sheet"], cfg["bases"])
    log(f"Cropping {len(todo)} afflatus icons from {url}")
    sheet = (ROOT / url[len("local:"):]).read_bytes() if url.startswith("local:") else http_get(url)
    if not sheet:
        log("  ! sprite sheet not found; the site will fall back to colored dots")
        return
    from pngcrop import crop_square_pngs
    AFFLATUS_DIR.mkdir(parents=True, exist_ok=True)
    for name, png in crop_square_pngs(sheet, todo).items():
        (AFFLATUS_DIR / f"{name}.png").write_bytes(png)
        log(f"  + {name}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", help="comma-separated character names or ids")
    ap.add_argument("--kinds", help="comma-separated art kinds (default: all in art_sources.json)")
    ap.add_argument("--include-unreleased", action="store_true")
    ap.add_argument("--force", action="store_true", help="re-download even if the file exists")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    cfg = load_art_sources()
    chars = load_json(CHARACTERS_JSON)
    if not chars:
        die("data/characters.json missing; run scripts/fetch_data.py first")
    kinds = [k.strip() for k in args.kinds.split(",")] if args.kinds else list(cfg["kinds"])
    for k in kinds:
        if k not in cfg["kinds"]:
            die(f"unknown art kind '{k}' (art_sources.json has: {', '.join(cfg['kinds'])})")

    if not args.include_unreleased:
        chars = [c for c in chars if c["released"]]
    if args.only:
        wanted = {w.strip().lower() for w in args.only.split(",")}
        chars = [c for c in chars if c["name"].lower() in wanted or str(c["id"]) in wanted]
        if not chars:
            die("no characters matched --only")

    overrides = load_overrides()
    manifest = load_json(ART_MANIFEST_JSON, {}) or {}
    jobs = [(c, k) for c in chars for k in kinds]
    log(f"Resolving {len(jobs)} images ({len(chars)} characters x {len(kinds)} kinds) ...")

    def work(job):
        c, k = job
        return (c, k, *resolve_one(c, k, cfg, overrides, args.force, args.dry_run))

    missing, fetched, cached = [], 0, 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for c, k, path, source in pool.map(work, jobs):
            if args.dry_run:
                log(f"  {c['name']:<20} {k:<10} {'cached' if source == 'cached' else source}")
                continue
            if path:
                manifest.setdefault(str(c["id"]), {})[k] = path
                if source == "cached":
                    cached += 1
                else:
                    fetched += 1
                    log(f"  + {c['name']:<20} {k:<10} {source}")
            else:
                manifest.get(str(c["id"]), {}).pop(k, None)
                missing.append((c, k, source))

    if args.dry_run:
        return
    if not args.only and not args.kinds:
        fetch_afflatus_icons(cfg, args.force)
    save_json(ART_MANIFEST_JSON, dict(sorted(manifest.items(), key=lambda kv: int(kv[0]))))
    log(f"Done: {fetched} downloaded, {cached} already on disk, {len(missing)} missing.")
    if missing:
        log("\nMissing art (the site shows a placeholder for these):")
        for c, k, why in missing:
            log(f"  - {c['name']} ({c['id']}) {k}: {why}")
        c, k, _ = missing[0]
        log("\nTo fill a gap by hand, save an image into art/manual/ and add to data/overrides.json:\n"
            f'  "manual_art": {{ "{c["id"]}": {{ "{k}": "your_file.png" }} }}')


if __name__ == "__main__":
    main()
