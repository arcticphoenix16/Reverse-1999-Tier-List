# Reverse: 1999 P0 Tier List

A static **team** tier list site (each tier holds teams, not single characters)
plus a small pipeline that pulls character data, the specific art you choose and
the in-game afflatus icons, then builds the page into `docs/` for GitHub Pages.

Python 3.9+ only. No packages to install.

## Quick start

```bash
python scripts/update.py              # fetch data, fetch art, build the site
# open docs/index.html in a browser
```

## Editing teams

```
py scripts\editor.py
```

This opens a team editor in your browser. From there you can:

- **Create** a team with **+ New team**. Every team has exactly 4 slots. Click an empty slot, then click characters in the panel on the right; the next empty slot fills automatically. You can also drag characters onto slots.
- **Add an alternative** by dropping a character onto a filled slot. Alternatives stack under the main character. To change which one is the main pick, drag one character onto another in the same slot to swap them.
- **Edit** the page title (the big heading), the **Patch** the list is for (shown on the site next to the update date), team names, notes, tier labels, colors and descriptions in place.
- **Move teams between tiers** by dragging a team's header. Drop it above or below another team, onto any tier, or onto the tier bar that appears at the top while you drag. The page scrolls when you drag near the edge.
- **Delete** a team with 🗑, or a member with the × that appears on hover.
- **Undo and redo** with <kbd>Ctrl+Z</kbd> and <kbd>Ctrl+Shift+Z</kbd>.

**Every change saves as you make it.** There's no Save button. Clicks, drags, deletes, undo and redo save immediately. Text fields save when you press <kbd>Enter</kbd> or click out of the field. Each save rewrites `tiers.txt` (keeping your comment header) and rebuilds the site, and the status at the top shows **All changes saved**. If the editor's command window is closed, the page keeps retrying and catches up once you start it again. `tiers.txt` as it was when the editor started is kept in `cache/tiers.backup.txt`. **View site** opens the rebuilt page. The editor only runs on your own machine, so commit and push to publish. Stop it with <kbd>Ctrl+C</kbd>.

You can still edit `tiers.txt` by hand. It's the single source of truth either way. The usual hand-editing loop is:

1. Edit `tiers.txt`. One team per line:
   ```
   [S | #e8573f | Clears all current content]
   Team name: Member, Member, Member / Alternative, Member | optional note
   ```
   The team name is optional. Teams have at most 4 slots, and `A / B` marks a slot either character can fill. A `-` marks an empty slot so positions are kept: `Lucy, -, -, Aleph` puts Aleph in slot 4. A plain name is the character's base form; add `E1`/`E2` for a euphoria version: `Druvis III E2`. The editors offer the base form and each euphoria as separate picks. In a note, `\n` starts a new line (the editor writes this for you when you press Enter in a note).
2. Run `python scripts/update.py --build-only`.
3. Commit and push.

## Mane's Bulletin scores page

A second page, `docs/mane/` (linked from the tier list), shows each main carry's best score on every Mane's Bulletin boss. Visitors can hide bosses, sort by any boss, search for a character and black out CN-only characters.

- **Data:** `mane.txt`. Rows are grouped by boss era under `[[Era 1]]`, `[[Era 2]]` lines; each era has its own list of carries. Each carry is a `[Row name | portrait character | footnote]` header, then one line per boss: `Boss name: score | A, B, C, D | optional note`. Scores are in 万, as in Chinese sources; the page shows millions.
- **Editing:** run the editor (`py scripts\editor.py`) and click **Mane score editor**, or go to `/mane-editor`. It autosaves like the team editor. A copy of `mane.txt` from when the editor started is kept in `cache/mane.backup.txt`.
- **Patch rankings:** in the Mane Score Editor, click **Patch Rankings…** and pick a patch to build a newspaper-style page, viewable only through the editor at `/mane-patch/<patch>/` (saved in `cache/mane_patch/`, never published): every carry ranked by its total on that patch's three bosses. The bosses of each patch's rotation come from the CN stage table (`activity128_stage.json`: one `activityId` = one rotation; `stage` 1–3 = its bosses) and are saved in `data/mane_rotations.json` by `mane.py --fetch`. Boss descriptions are written on the editor's boss cards and kept in `mane.txt` (`boss_desc: Boss | text` lines); each patch's additional credits are entered in the export panel and kept in `mane_export.json`. From the command line: `python scripts/mane_export.py 4.0`.
- **Build:** `python scripts/mane.py` rebuilds the page. `python scripts/mane.py --fetch` also refreshes the boss list (`data/mane_bosses.json`) and boss art (`docs/assets/boss/`). `update.py` runs both.

## Rotations page

A third page, `docs/rotations/`, lists teams; clicking one opens its skill-card rotation turn by turn (cards with rank stars and type labels, turn-start icons, notes, "Repeat" brackets, extra sections such as "If your 37 is P1+").

- **Data:** `rotations.json` (written by the editor; one line per card: `{"c": character id, "k": card key, "r": rank}`).
- **Editing:** run the editor and click **Rotation Editor**, or go to `/rotation-editor`. Pick the four members, then click or drag their cards into turns; click a placed card to change its rank, drag to move it (Ctrl/Alt-drag copies). A copy of `rotations.json` from when the editor started is kept in `cache/rotations.backup.json`.
- **Turn-start icons** (e.g. Rhiannon's special skill) are not in the character data: they are PNG files in `art/markers/`, picked by hand. Add a file there and it shows up in the editor's icon picker.
- **Build:** `python scripts/rotations.py` rebuilds the page and fetches art for the teams' cards. `--fetch` also refreshes the CN skill tables and `data/skill_cards.json` (`skill_effect.json` is about 85 MB). `update.py` runs it.

## The pipeline

| Step | Script | Reads | Writes |
|---|---|---|---|
| 1. Data | `scripts/fetch_data.py` | `character.json` and `skin.json` from re1999-data (CN) and re1999-data-global | `data/characters.json` (names in English and Chinese, rarity, afflatus, skins, CN/Global release status) |
| 2. Art | `scripts/fetch_art.py` | `art_sources.json`, `data/overrides.json` | `docs/assets/art/<kind>/…`, `data/art_manifest.json` |
| 3. Site | `scripts/build_site.py` | `tiers.txt`, the files above | `docs/index.html` |

`fetch_data.py` prints any characters that are new since the last run, so you know who still needs a tier. It also lists characters that have just reached Global.

## Source map (exact paths, no searching needed)

Every upstream file the pipeline uses is listed here. The URLs are defined in `scripts/common.py` (data) and `art_sources.json` (art), so change them there and update this table. **Don't browse or search the upstream repos to find things**: if a file you need isn't listed here, add it to this table once you've found it.

### Character data — St-Pavlov-Foundation (raw files, branch `main`)

| What | URL | Fields used |
|---|---|---|
| CN characters (primary list; array order = CN release order) | `https://raw.githubusercontent.com/St-Pavlov-Foundation/re1999-data/main/data/json/character.json` | `id`, `name` (language key), `nameEng`, `rare` (+1 = stars), `career` (afflatus 1–6), `dmgType`, `skinId`, `isOnline` (`"1"` = released), `heroType` (`0` = not a playable unit) |
| CN skins | `…/re1999-data/main/data/json/skin.json` | `id`, `characterId`, `characterSkinNameEng` |
| CN banners (debut patch) | `…/re1999-data/main/data/json/summon_pool.json` | `upWeight` (featured ids, `#`/`\|`-separated), patch from `prefabPath` (`version_4_1/…`), `desc` (`§4.1`) or `banner` (`v4a1…`) |
| CN euphorias | `…/re1999-data/main/data/json/character_destiny.json` | `heroId`, `facetsId` (`#`-separated; E number = facet id % 100) |
| Global characters / skins / euphorias | same three file names under `https://raw.githubusercontent.com/St-Pavlov-Foundation/re1999-data-global/main/data/json/` | as above; a CN id missing here = CN-only |
| Global English text (in-game names like "37") | `https://raw.githubusercontent.com/St-Pavlov-Foundation/re1999-data-global/main/data/configs/language/language_en.json` (~20 MB) | rows `{key, content}`; `key` matches `character.json` `name` |
| Euphoria patch history | `https://api.github.com/repos/St-Pavlov-Foundation/re1999-data/commits?path=data/json/character_destiny.json&per_page=60`, then `https://raw.githubusercontent.com/St-Pavlov-Foundation/re1999-data/<sha>/data/json/{character_destiny,summon_pool}.json` | only for euphorias not in `data/euphoria_patches.json` yet; results are cached there |

Downloads are cached in `cache/raw/` (gitignored). `python scripts/fetch_data.py --offline` reuses the cache.

### Art — myssal/Reverse-1999-CN-Asset (raw files, branch `master`)

Base: `https://raw.githubusercontent.com/myssal/Reverse-1999-CN-Asset/master`

| Kind | Path | Used for |
|---|---|---|
| `icon` | `singlebg/headicon_small/{skin_id}.png` | square portrait on every tile |
| `portrait` | `singlebg/headicon_middle/{skin_id}.png`, fallback `singlebg/headicon_large/{skin_id}.png` | "Tall art" view |

`{skin_id}` is the character's `skinId` from `character.json` (e.g. `300301` = character `3003`, skin 01), or the skin chosen in `data/overrides.json`.

### Mane's Bulletin bosses (for the planned scores page)

Mane's Bulletin is activity type 128 in the data. All files under `…/re1999-data/main/data/json/` (Global: same names under `re1999-data-global`).

| What | File | Fields used |
|---|---|---|
| Boss lineup per rotation | `activity128_stage.json` | `activityId` (rotation; leading digits = patch, e.g. `14110` → 4.1, `13916` → 3.9, `138520` = special), `stage` (1–3 = boss slot), `name_en`, `name` (中文), `isActivity`, `bossRushMainItemBossSprite` (art name, e.g. `v4a1_bossrush_boss1`), `skinIds` (boss skin) |
| Stage → episode | `activity128_episode.json` | `activityId`, `stage`, `layer`, `episodeId` |
| Episode → battle | `episode.json` | `id`, `battleId` |
| Battle rules (afflatus advantage, stat bonus, penalties) | `battle.json` → `rule.json` | `battle.additionRule` (`1#<ruleId>\|1#<ruleId>`), `rule.desc` (CN text in the CN repo; English in the Global repo once released) |
| Boss unit | `battle.json` → `monster_group.json` → `monster.json` | `monsterGroupIds` → `bossId` → monster `skinId` |

Boss art (CN asset repo): `singlebg/bossrush/boss/{bossRushMainItemBossSprite}_01.png`, `_02.png`, `_03.png` (three crops of the same boss; `_02` is the middle one used in the spreadsheet).

### Skill cards (for the rotations page)

| What | File / path | Fields |
|---|---|---|
| A character's skills | `…/re1999-data/main/data/json/character.json` | `skill` = `"1#S1r1#S1r2#S1r3\|2#S2r1#S2r2#S2r3"`, `exSkill` = ultimate id |
| Skill list | `…/data/json/skill.json` (CN) | `id`, `name` (CN), `icon` (art file), `skillRank`, `skillEffect`, `heroId` |
| Card type | `…/data/json/skill_effect.json` (CN) | `showTag` (label: 1/2 Attack, 3 Debuff, 4 Buff, 5 Counter, 6 Health, 8/11/12 Versatile, 9 Channel, 13 Adaptive, 14 Energy), `isBigSkill` |
| Card art | CN asset repo `singlebg/fight/skill/{icon}.png` | 288×376 (ultimates 256×436); halved when Pillow is installed. A file in `art/skill/<icon>.png` wins (for new cards the asset repo doesn't have yet), then a local clone named `Reverse-1999-CN-Asset` next to this repo (or `R1999_CN_ASSETS`), then the download. |
| Type labels | CN asset repo `singlebg/fight/attribute/attribute_{showTag}.png` | copied to `art/ui/label_{N}.png` |
| Rank stars | UTTU `/ui/xx1.webp` (lit), `/ui/xx2.webp` (unlit) | saved as `art/ui/star_lit.png`, `star_unlit.png` |
| Rhiannon's special icon | CN asset repo `atlassrc/ui_modules/fight_2/leimeier/fight_leimeier_btn.png` | `art/markers/rhiannon_special.png` |
| Breakthrough icons | `atlassrc/ui_modules/fight_2/breakthrough/fight_breakthrough_icon_{1-3}.png` | `art/markers/breakthrough_{N}.png` |

### Local files (in this repo, not downloaded)

| File | What |
|---|---|
| `art/sheets/card_asset.png` | UI sprite sheet holding the six afflatus glyphs (a local copy from the game client). Crop boxes are in `art_sources.json` → `afflatus_icons`. |
| `art/manual/impromptu_star.png` | Impromptu Incantation (Star) portrait, from the CN asset repo: `singlebg/headicon_small/76008111.png`. |
| `art/manual/impromptu_plant.png` | Impromptu Incantation (Plant) portrait: no separate file exists in the asset repo, so this is the Star icon recolored to green (hue shifted about -90°). |
| `art/manual/any_sustain.png` | "Any Sustain" portrait (drawn for this site, not game art): a placeholder pick for a healer slot anyone can fill. Defined in `data/overrides.json` → `extra_characters` with `"placeholder": true`. |
| `art/manual/` | Hand-picked art for gaps (e.g. saved from [UTTU](https://uttu.merui.net)), mapped in `data/overrides.json` → `manual_art`. |

## Choosing which art to pull

`art_sources.json` defines art **kinds**. Each kind is a list of URL templates, tried in order:

```json
"bases": { "cn": "https://raw.githubusercontent.com/myssal/Reverse-1999-CN-Asset/master" },
"kinds": {
  "icon":     { "sources": ["{cn}/singlebg/headicon_small/{skin_id}.png"] },
  "portrait": { "sources": ["{cn}/singlebg/headicon_middle/{skin_id}.png"] }
},
"site": { "tile": "icon", "alt": "portrait" }
```

- Placeholders: `{skin_id}` (e.g. `300301`), `{char_id}` (e.g. `3003`), and any name under `bases`.
- A source may be `local:art/manual/{char_id}.png` to use files kept in this repo.
- `site.tile` picks the kind shown on tiles. `site.alt` picks the kind for the "Tall art" view (`null` hides the toggle).
- Add as many kinds as you like. `fetch_art.py --kinds a,b` grabs only those, and `--dry-run` shows the URLs it would try.

Per character, in `data/overrides.json`:

- `skin`: use a specific skin's art, e.g. `{ "3003": 300302 }`. Skin ids for each character are in `data/characters.json`. If that skin isn't found, the default skin is used.
- `manual_art`: drop a file into `art/manual/` (for gaps, e.g. something you saved from UTTU) and map it: `{ "3157": { "icon": "narcissus.png" } }`.

Downloads are cached in `docs/assets/art/`. Re-runs only fetch what's missing. Use `--force` to refresh.

### Afflatus icons

The game has no standalone afflatus icon files. The glyphs live inside a UI sprite sheet, kept locally at `art/sheets/card_asset.png`. `fetch_art.py` crops the six icons into `docs/assets/afflatus/`, using the `afflatus_icons` boxes in `art_sources.json`. If Pillow is installed, it's used for the crop. Otherwise a built-in pure-Python PNG reader handles it. If the sheet is ever replaced, update the filename and boxes in `art_sources.json`. Until the icons exist, the site falls back to colored dots.

## CN first, with a Global spoiler shield

The site follows the **CN server**. A character is included once the CN data flags it as released. English names are the ones shown in the Global game client, such as "37", "6" and "J", looked up from the client's English text. CN-only characters, who aren't in that text yet, use the CN data's English field. The data's other spellings, like "Thirty-seven", still work in `tiers.txt`. Characters that aren't on Global yet get a red **CN** badge.

- **Show CN Spoilers** on each page: switched off, CN-only characters (and bosses and spoiler rotation groups) are blacked out, so Global players can browse without spoilers. Visitors can toggle it, and their choice is remembered. To make blacked-out the default, set `blackout_cn: yes` at the top of `tiers.txt` (or `no` to start with everyone visible).
- **Patch badges:** CN-only characters show the CN patch they debuted in (e.g. **4.1**), taken from the earliest CN banner featuring them. Characters that never had a banner get the patch of the character released just before them.
- **Euphoria badges:** every euphoria pick shows **E1** or **E2**. If that euphoria is on CN but not Global yet, the badge adds the patch it arrived in (e.g. **E2 4.1**). The update finds these by comparing the CN and Global euphoria tables. The euphoria data has no patch field, so the patch comes from the data repo's update history, and the result is cached in `data/euphoria_patches.json`.
- **Badges update themselves:** once Global catches up (say, to 4.0), the next update drops every 4.0 badge, because those characters and euphorias are no longer ahead of Global.
- **Setting the Global patch by hand:** the datamined Global data can lag behind the real Global server. In the team editor, fill in **Global is on** (saved as `global_patch: 4.0` in `tiers.txt`). Characters, euphorias and Mane bosses from that patch or earlier then stop counting as CN spoilers on both public pages, whatever the data says. Leave it empty to go by the data.
- **Chinese names** work in search on the site and in the editor. They're also accepted in `tiers.txt`.
- Datamined characters can show up before they're actually out. To hide or force one, use `exclude_ids` / `include_ids` in `data/overrides.json`.

## Publishing

1. Push this repo to GitHub.
2. Go to Settings → Pages → Build from branch → `main` / `docs`.
3. Optional: `.github/workflows/update.yml` re-runs the full pipeline every Thursday and on manual trigger, then commits the results if anything changed. It doesn't run on your pushes, since the editor already rebuilds `docs/`. If it has committed since your last push, run `git pull` before `git push`. Enable it under Settings → Actions → Workflow permissions → *Read and write*.

## Credits

Reverse: 1999 and all character artwork © Bluepoch Co., Ltd. This is an unofficial fan project, not affiliated with or endorsed by Bluepoch. The site footer carries this credit. Keep it if you change the template.

- Art: [myssal/Reverse-1999-CN-Asset](https://github.com/myssal/Reverse-1999-CN-Asset) (datamined CN client assets)
- Data: [St-Pavlov-Foundation/re1999-data](https://github.com/St-Pavlov-Foundation/re1999-data) (CN) and [re1999-data-global](https://github.com/St-Pavlov-Foundation/re1999-data-global)
- Reference: [UTTU](https://uttu.merui.net)

The pipeline code in `scripts/` is yours to license however you like. The license doesn't extend to the game art.
