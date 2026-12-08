# Notes for AI agents working on this repo

- **Upstream sources are already mapped.** Every data file, art path and field this project uses is listed in `README.md` → "Source map". Use those exact URLs. Do not clone, browse, list or search the upstream repositories (St-Pavlov-Foundation/re1999-data, re1999-data-global, myssal/Reverse-1999-CN-Asset) to look for files. If you genuinely need a file that isn't listed, ask the user first, then add it to the Source map.
- Source URLs live in code in two places only: `scripts/common.py` (data) and `art_sources.json` (art). Keep the README table in sync when you change them.
- Raw downloads are cached in `cache/raw/`. Prefer `python scripts/fetch_data.py --offline` and `python scripts/update.py --build-only` when you don't need fresh upstream data.
- `tiers.txt` is the user's content (the tier list itself). Don't rewrite it except through the editor or when asked.
- Python standard library only (Pillow optional). Pipeline: `fetch_data.py` → `fetch_art.py` → `build_site.py`, all run by `scripts/update.py`. Public site output: `docs/`.
- Art is © Bluepoch. Keep the footer credit in `scripts/template.html`.
