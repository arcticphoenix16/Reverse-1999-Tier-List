"""Team skill rotations: card catalog, card art and the Rotations page.

  python scripts/rotations.py            # build docs/rotations/index.html from rotations.json
  python scripts/rotations.py --fetch    # refresh the skill tables first (CN skill.json + skill_effect.json)

rotations.json is written by the editor (py scripts\\editor.py, then "Rotation Editor").
Each team has sections ("P0 rotation", "If your 37 is P1+"), each section has turns, each turn has
cards (character + card + rank), an optional turn-start icon and a note.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import sys
from pathlib import Path

from build_site import ahead_of_global, parse_patch, parse_tiers, split_key
from common import (
    ART_MANIFEST_JSON, CACHE_DIR, CHARACTERS_JSON, DATA_DIR, DATA_SOURCES, ROOT, SITE_DIR, TIERS_TXT,
    http_get, load_art_sources, load_json, log,
)

ROT_JSON = ROOT / "rotations.json"
CARDS_JSON = DATA_DIR / "skill_cards.json"
TEMPLATE = ROOT / "scripts" / "rotations_template.html"
OUT_HTML = SITE_DIR / "rotations" / "index.html"
SKILL_ART_DIR = SITE_DIR / "assets" / "skill"
MARKER_SRC = ROOT / "art" / "markers"     # turn-start icons (hand-picked from the game files, see README)
MARKER_DIR = SITE_DIR / "assets" / "markers"
UI_SRC = ROOT / "art" / "ui"              # card type labels and rank stars
# Card art: one picture per skill, shared by its ranks. Named by the skill's "icon" field.
SKILL_ART_URL = "{cn}/singlebg/fight/skill/{icon}.png"
# Optional local copy of the CN asset repo (same folder layout), used before downloading. Set R1999_CN_ASSETS,
# or keep a clone named Reverse-1999-CN-Asset next to this repo.
LOCAL_ASSETS = Path(os.environ.get("R1999_CN_ASSETS") or ROOT.parent / "Reverse-1999-CN-Asset")
# Cards that copy another card you choose: the editor gives them a slot in the corner for the copied card.
COPY_CARDS = {
    "31390131",  # Lorentz Butterfly, ultimate
}
MANUAL_SKILL_DIR = ROOT / "art" / "skill"   # hand-added card art, named <icon>.png (see README)
SKILL_FILES = ["skill.json", "skill_effect.json"]
# skill_effect "showTag" -> the label printed on the card (art/ui/label_<tag>.png)
TAGS = {1: "Attack", 2: "Attack", 3: "Debuff", 4: "Buff", 5: "Counter", 6: "Health", 8: "Versatile", 9: "Channel",
        11: "Versatile", 12: "Versatile", 13: "Adaptive", 14: "Energy"}


# --- card catalog ---------------------------------------------------------------

def fetch_tables() -> None:
    # character.json too: the catalog takes each character's skills from it, so a stale copy leaves new characters out
    for f in SKILL_FILES + ["character.json"]:
        log(f"  fetching CN {f} ...")
        body = http_get(f"{DATA_SOURCES['cn']}/{f}", timeout=180)
        if body:
            (CACHE_DIR / "cn").mkdir(parents=True, exist_ok=True)
            (CACHE_DIR / "cn" / f).write_bytes(body)


def build_catalog() -> dict:
    """{char id: [card, ...]} for every character, from the CN skill tables. Written to data/skill_cards.json.

    A card: key (skill id of rank 1), slot (S1, S2, Ultimate, Extra), name_cn, tag (label), ranks (has 1-3 stars),
    icon (art file name).
    """
    paths = [CACHE_DIR / "cn" / f for f in SKILL_FILES] + [CACHE_DIR / "cn" / "character.json"]
    if not all(p.exists() for p in paths):
        return load_catalog()
    skills = {r["id"]: r for r in load_json(paths[0], [])}
    effects = {r["id"]: r for r in load_json(paths[1], [])}
    raw = {c["id"]: c for c in load_json(paths[2], [])}
    by_hero: dict[int, list] = {}
    for s in skills.values():
        by_hero.setdefault(s.get("heroId"), []).append(s)

    def card(sid, slot):
        s = skills.get(sid)
        if not s or not s.get("icon"):
            return None
        e = effects.get(s.get("skillEffect"), {})
        return {"key": str(sid), "slot": slot, "name_cn": s.get("name", ""), "tag": e.get("showTag") or 0,
                "ranks": slot != "Ultimate", "icon": int(s["icon"])}

    out = {}
    for cid, c in raw.items():
        cards, seen = [], set()
        for part in str(c.get("skill") or "").split("|"):
            bits = part.split("#")
            if len(bits) >= 2 and bits[1].isdigit():
                k = card(int(bits[1]), f"S{bits[0]}")
                if k:
                    cards.append(k); seen.add((k["icon"], k["name_cn"]))
        if str(c.get("exSkill") or "").isdigit():
            k = card(int(c["exSkill"]), "Ultimate")
            if k:
                cards.append(k); seen.add((k["icon"], k["name_cn"]))
        if not cards:
            continue
        # extra cards: other playable cards in the kit (enhanced versions, extra-action cards, ...)
        extras = {}
        for s in sorted(by_hero.get(cid, []), key=lambda s: s["id"]):
            e = effects.get(s.get("skillEffect"), {})
            name = s.get("name", "")
            if not s.get("icon") or not e.get("showTag") or e.get("isBigSkill") or name.startswith("§"):
                continue
            if (int(s["icon"]), name) in seen:
                continue
            g = extras.setdefault((int(s["icon"]), name), {"key": str(s["id"]), "slot": "Extra", "name_cn": name,
                                                            "tag": e["showTag"], "ranks": False, "icon": int(s["icon"])})
            if s.get("skillRank"):
                g["ranks"] = True
        cards += list(extras.values())
        out[str(cid)] = cards
    CARDS_JSON.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return with_moves(out)


def load_catalog() -> dict:
    return with_moves(load_json(CARDS_JSON, {}) or {})


# Moving a card in battle (any character's) costs an action, like playing one. Every character gets a "Move" card
# for that: it isn't in the game data, so it's added here (key "move", drawn with the character's portrait).
MOVE_KEY = "move"
MERGE_KEY = "merge"   # "Merge <character> card": merging two of their cards, as one compact card (key "merge")


AP_CHAR, AP_KEY = "0", "ap"   # the "AP" card: spend an action point however you like (merge, play or move); not tied to a character


def with_moves(catalog: dict) -> dict:
    """Add the made-up cards to every character, after their real ones: Move, Merge, Any Action."""
    for cards in catalog.values():
        if not cards:
            continue
        cards[:] = [c for c in cards if c["key"] not in (MOVE_KEY, MERGE_KEY, AP_KEY)]
        cards.append({"key": MOVE_KEY, "slot": "Move", "name_cn": "移动卡牌", "tag": 0, "ranks": False, "icon": None, "move": True})
        cards.append({"key": MERGE_KEY, "slot": "Merge", "name_cn": "合成卡牌", "tag": 0, "ranks": False, "icon": None, "move": True, "kind": "merge"})
        cards.append({"key": AP_KEY, "slot": "AP", "name_cn": "行动点", "tag": 0, "ranks": False, "icon": None, "ap": True})
    catalog[AP_CHAR] = [{"key": AP_KEY, "slot": "AP", "name_cn": "行动点", "tag": 0, "ranks": False, "icon": None, "ap": True}]
    return catalog


# --- art ---------------------------------------------------------------------

def ensure_card_art(icons, offline: bool = False) -> list:
    """Download missing card art into docs/assets/skill/. Returns the icons that are still missing."""
    bases = load_art_sources()["bases"]
    SKILL_ART_DIR.mkdir(parents=True, exist_ok=True)
    missing = []
    for icon in sorted(set(icons)):
        dest = SKILL_ART_DIR / f"{icon}.png"
        if dest.exists():
            continue
        manual = MANUAL_SKILL_DIR / f"{icon}.png"   # your own file wins (e.g. a new patch's art the asset repo doesn't have yet)
        local = LOCAL_ASSETS / "singlebg" / "fight" / "skill" / f"{icon}.png"
        src = manual if manual.exists() else local if local.exists() else None
        body = src.read_bytes() if src else None if offline else http_get(SKILL_ART_URL.format(icon=icon, **bases))
        if not body:
            missing.append(icon)
            continue
        dest.write_bytes(body)
        shrink(dest)
        log(f"  card art: {icon}")
    return missing


def shrink(path) -> None:
    """Card art is 288x376; pages show it at about 72 px wide. Halve it when Pillow is available."""
    try:
        from PIL import Image
    except ImportError:
        return
    with Image.open(path) as im:
        im.load()
        if im.width <= 160:
            return
        small = im.resize((im.width // 2, im.height // 2), Image.LANCZOS)
    small.save(path)


def copy_ui_assets() -> None:
    SKILL_ART_DIR.mkdir(parents=True, exist_ok=True)
    MARKER_DIR.mkdir(parents=True, exist_ok=True)
    for src, dest_dir in [(p, SKILL_ART_DIR) for p in UI_SRC.glob("*.png")] + [(p, MARKER_DIR) for p in MARKER_SRC.glob("*.png")]:
        dest = dest_dir / src.name
        if not dest.exists() or dest.stat().st_mtime < src.stat().st_mtime:
            shutil.copyfile(src, dest)


def markers() -> list:
    """Turn-start icons available in the editor: [{id, label}] from art/markers/*.png."""
    return [{"id": p.stem, "label": p.stem.replace("_", " ").title()} for p in sorted(MARKER_SRC.glob("*.png"))]


# --- rotations.json --------------------------------------------------------------

def load_rotations() -> dict:
    data = load_json(ROT_JSON, None)
    return data if isinstance(data, dict) else {"title": "Team Rotations", "teams": []}


def dump_rotations(data: dict) -> str:
    """rotations.json, readable in a diff: one line per card."""
    flat = {}
    def fold(card):
        token = f"@@card{len(flat)}@@"
        flat[token] = json.dumps(card, ensure_ascii=False)
        return token
    data = json.loads(json.dumps(data))
    for t in data.get("teams", []):
        for sec in t.get("sections", []):
            for turn in sec.get("turns", []):
                turn["cards"] = [fold(c) for c in turn.get("cards", [])]
    text = json.dumps(data, ensure_ascii=False, indent=2)
    return re.sub(r'"(@@card\d+@@)"', lambda m: flat[m.group(1)], text) + "\n"


def stamp_updated(new: dict, old: dict, today: str) -> None:
    """Give each team in `new` its last-changed date: kept from `old` when the team is unchanged, else `today`."""
    def body(t):
        return json.dumps({k: v for k, v in t.items() if k != "updated"}, sort_keys=True, ensure_ascii=False)
    before = {t.get("id"): t for t in (old or {}).get("teams") or []}
    for t in new.get("teams") or []:
        prev = before.get(t.get("id"))
        t["updated"] = prev.get("updated") or today if prev and body(prev) == body(t) else today


def slug(text: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "team"
    s, n = base, 2
    while s in taken:
        s, n = f"{base}-{n}", n + 1
    taken.add(s)
    return s


def marker_card(marker):
    """A turn-start icon can be a skill card instead of an icon file: "card:<char id>/<card key>"."""
    m = re.fullmatch(r"card:(\d+)/(\w+)", str(marker or ""))
    return {"c": m.group(1), "k": m.group(2), "r": 0} if m else None


def clean_card(c, catalog, errors, team):
    cid, key = str(c.get("c")), str(c.get("k"))
    cd = next((x for x in catalog.get(cid, []) if x["key"] == key), None)
    if not cd:
        errors.append(f"{team['name'] or 'a team'}: unknown card {cid}/{key}")
        return None
    return {"c": cid, "k": key, "r": max(1, min(3, int(c.get("r") or 1))) if cd["ranks"] else 0}


def clean_rotations(data: dict, catalog: dict) -> tuple[dict, list]:
    """Normalize what the editor sends and check every card exists. Returns (data, errors)."""
    errors = []
    # groups: headings that sort teams on the page ("4.0", "Legacy", ...); each team names its group, "" = none
    groups = []
    for g in data.get("groups") or []:
        g = " ".join(str(g or "").split())
        if g and g not in groups:
            groups.append(g)
    out = {"title": str(data.get("title") or "Team Rotations").strip(), "updated": data.get("updated", ""), "groups": groups, "teams": []}
    ids = set()
    for t in data.get("teams") or []:
        group = " ".join(str(t.get("group") or "").split())
        if group and group not in groups:
            groups.append(group)
        team = {"id": str(t.get("id") or "").strip(), "name": str(t.get("name") or "").strip(), "group": group,
                "members": [str(m) if m else None for m in (t.get("members") or [])][:4], "note": str(t.get("note") or ""),
                "sections": []}
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(t.get("updated") or "")):
            team["updated"] = t["updated"]   # the day this team last changed (stamp_updated sets it on save)
        team["members"] += [None] * (4 - len(team["members"]))
        team["id"] = slug(team["id"] or team["name"] or "team", ids)
        for s in t.get("sections") or []:
            sec = {"title": str(s.get("title") or ""), "turns": [], "repeat": None}
            rp = s.get("repeat") or {}
            try:
                a, b = int(rp.get("from") or 0), int(rp.get("to") or 0)
                if a and b and b >= a:
                    sec["repeat"] = {"from": a, "to": b, "label": str(rp.get("label") or "Repeat")}
            except (TypeError, ValueError):
                pass
            for turn in s.get("turns") or []:
                cards = []
                for c in turn.get("cards") or []:
                    card = clean_card(c, catalog, errors, team)
                    if not card:
                        continue
                    # x: a card this card copies or points at (e.g. the card Lorentz Butterfly's ultimate copies)
                    x = clean_card(c.get("x"), catalog, errors, team) if isinstance(c.get("x"), dict) else None
                    if x:
                        card["x"] = x
                    if c.get("p"):   # tagged "Precast"
                        card["p"] = True
                    # merged with the card before it: only the same card at the same rank (below 3) can merge
                    prev = cards[-1] if cards else None
                    if c.get("m") and prev and (prev["c"], prev["k"], prev["r"]) == (card["c"], card["k"], card["r"]) and 0 < card["r"] < 3:
                        card["m"] = True
                    elif c.get("o") and prev:   # either this card or the one before it
                        card["o"] = True
                    cards.append(card)
                marker = str(turn.get("marker") or "")
                if marker_card(marker) and not clean_card(marker_card(marker), catalog, errors, team):
                    marker = ""
                sec["turns"].append({"label": str(turn.get("label") or ""), "marker": marker,
                                     "cards": cards, "note": str(turn.get("note") or "")})
            team["sections"].append(sec)
        out["teams"].append(team)
    # a group's CN patch ("4.2"): while Global is behind it, the whole group counts as a CN spoiler
    gp = {}
    for g, p in (data.get("group_patches") or {}).items():
        g, p = " ".join(str(g or "").split()), str(p or "").strip()
        if g in groups and p and parse_patch(p):
            gp[g] = p
    out["group_patches"] = gp
    return out, errors


# --- page ---------------------------------------------------------------------

def build(fetch: bool = False) -> int:
    chars = load_json(CHARACTERS_JSON) or []
    if not chars:
        print("data/characters.json missing; run scripts/update.py first", file=sys.stderr)
        return 1
    if fetch:
        fetch_tables()
    catalog = build_catalog() if fetch or not CARDS_JSON.exists() else load_catalog()
    data, errors = clean_rotations(load_rotations(), catalog)
    if errors:
        print("rotations.json has problems:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1
    by_id = {c["id"]: c for c in chars}
    manifest = load_json(ART_MANIFEST_JSON, {}) or {}
    tile_kind = load_art_sources()["site"]["tile"]
    up = "../"

    # art for every card of every team member (the editor's palette needs them too)
    member_ids = {split_key(m)[0] for t in data["teams"] for m in t["members"] if m}
    used = {c2["c"] for t in data["teams"] for s in t["sections"] for turn in s["turns"]
            for c in turn["cards"] + ([marker_card(turn["marker"])] if marker_card(turn["marker"]) else [])
            for c2 in [c] + ([c["x"]] if c.get("x") else [])}
    icons = [c["icon"] for cid in {str(i) for i in member_ids} | used for c in catalog.get(cid, []) if c["icon"]]
    missing = ensure_card_art(icons)
    copy_ui_assets()

    tiers_meta = {}
    try:
        tiers_meta, _ = parse_tiers(TIERS_TXT.read_text(encoding="utf-8")) if TIERS_TXT.exists() else ({}, [])
    except ValueError:
        pass
    gp = tiers_meta.get("global_patch")

    pchars = {}
    for m in {m for t in data["teams"] for m in t["members"] if m}:
        cid, e = split_key(m)
        c = by_id.get(cid)
        if not c:
            continue
        art = manifest.get(str(cid), {}).get(tile_kind)
        eu = next((x for x in c.get("euphorias") or [] if x["e"] == e), None)
        e_new = bool(eu and eu.get("new") and ahead_of_global(eu.get("patch"), gp))   # euphoria not on Global yet
        pchars[m] = {"name": c["name"], "e": e, "cn_only": c.get("cn_only", False) and ahead_of_global(c.get("patch"), gp),
                     "e_new": e_new, "e_patch": eu.get("patch") if e_new else None,
                     "patch": c.get("patch"), "tile": up + art if art else None}
    cards = {}
    for t in data["teams"]:
        for s in t["sections"]:
            for turn in s["turns"]:
                for c in turn["cards"] + [c["x"] for c in turn["cards"] if c.get("x")] + ([marker_card(turn["marker"])] if marker_card(turn["marker"]) else []):
                    k = f"{c['c']}/{c['k']}"
                    if k in cards:
                        continue
                    cd = next(x for x in catalog[c["c"]] if x["key"] == c["k"])
                    ch = by_id.get(int(c["c"]), {})
                    if cd.get("ap"):   # the "AP" card: any action, player's choice; a character's AP shows their portrait
                        face = manifest.get(str(c["c"]), {}).get(tile_kind) if c["c"] != AP_CHAR else None
                        cards[k] = {"art": up + face if face else "", "tag": 0, "ult": False, "ranks": False, "slot": "AP", "ap": True,
                                    "char": ch.get("name", "Any") if c["c"] != AP_CHAR else "Any",
                                    "cn_only": ch.get("cn_only", False) and ahead_of_global(ch.get("patch"), gp)}
                        continue
                    if cd.get("move"):   # "Move <character> card": the character's portrait instead of card art
                        face = manifest.get(str(c["c"]), {}).get(tile_kind)
                        cards[k] = {"art": up + face if face else "", "tag": 0, "ult": False, "ranks": False, "slot": cd["slot"], "move": True,
                                    "kind": cd.get("kind", "move"),
                                    "char": ch.get("name", c["c"]), "cn_only": ch.get("cn_only", False) and ahead_of_global(ch.get("patch"), gp)}
                        continue
                    cards[k] = {"art": f"{up}assets/skill/{cd['icon']}.png", "tag": cd["tag"], "ult": cd["slot"] == "Ultimate",
                                "ranks": cd["ranks"], "slot": cd["slot"], "char": ch.get("name", c["c"]),
                                "cn_only": ch.get("cn_only", False) and ahead_of_global(ch.get("patch"), gp)}
    payload = {
        "title": data["title"], "updated": data.get("updated") or dt.date.today().isoformat(),
        "groups": data["groups"], "chars": pchars,
        "group_patches": data.get("group_patches", {}),
        "spoil_groups": [g for g, p in data.get("group_patches", {}).items() if ahead_of_global(p, gp)],
        # a team with no members yet is a draft from the editor: not shown on the page
        "teams": [t for t in data["teams"] if any(t["members"])], "cards": cards, "tags": TAGS,
        "label_dir": f"{up}assets/skill/", "marker_dir": f"{up}assets/markers/",
        "blackout_cn": str(tiers_meta.get("blackout_cn", "no")).lower() in ("yes", "true", "1"),
    }
    data_js = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = TEMPLATE.read_text(encoding="utf-8").replace("__TITLE__", html.escape(data["title"])).replace("__DATA__", data_js)
    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(page, encoding="utf-8", newline="\n")
    log(f"Built docs/rotations/index.html: {len(payload['teams'])} teams shown.")
    if missing:
        log("No card art yet for: " + ", ".join(map(str, missing)) + "  (offline? run scripts/rotations.py again)")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fetch", action="store_true", help="refresh the CN skill tables first")
    args = ap.parse_args()
    sys.exit(build(args.fetch))
