"""Mane's Bulletin high-score table: boss data, boss art and the scores page.

  python scripts/mane.py            # build docs/mane/index.html from mane.txt
  python scripts/mane.py --fetch    # refresh the boss list and boss art first, then build

mane.txt holds the best score per main carry on every boss (scores in 万, as in
Chinese sources; the page shows millions). Edit it by hand or with the editor
(py scripts\\editor.py, then "Scores editor").
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import html
import json
import re
import sys

from build_site import (
    AFFLATUS_ICON_DIR, ahead_of_global, EUPH_SUFFIX_RE, escape_note, fold, make_lookup, member_key, parse_tiers, split_key, unescape_note,
)
from common import (
    ART_MANIFEST_JSON, CACHE_DIR, CHARACTERS_JSON, DATA_DIR, DATA_SOURCES, ROOT, SITE_DIR, TIERS_TXT,
    http_get, load_art_sources, load_json, load_overrides, log,
)

MANE_TXT = ROOT / "mane.txt"
BOSSES_JSON = DATA_DIR / "mane_bosses.json"
ROTATIONS_JSON = DATA_DIR / "mane_rotations.json"   # which 3 bosses each patch's rotation has
BOSS_ART_DIR = SITE_DIR / "assets" / "boss"
TEMPLATE = ROOT / "scripts" / "mane_template.html"
OUT_HTML = SITE_DIR / "mane" / "index.html"

# Mane's Bulletin is activity 128 in the game data. activity128_stage.json lists every rotation's three bosses.
STAGE_FILE = "activity128_stage.json"
# Boss art: three crops of the same picture (_01 tall, _02 wide, _03 square-ish). _02 fits a column header.
BOSS_ART_URL = "{cn}/singlebg/bossrush/boss/{sprite}_02.png"
# The stage table's "version" field is the boss era: 1 = 3.2-4.0, 2 = 4.1 onward. Era 0 (before 3.2) isn't tracked.
MIN_ERA = 1
TEAM_SIZE = 4
DEFAULT_TITLE = "Mane's Bulletin P0 High Scores"
META_ORDER = ["title", "bosses", "blackout_cn", "updated", "rules", "disclaimer"]
MULTILINE_META = {"rules", "disclaimer"}


# --- boss catalog -------------------------------------------------------------

def rotation_patch(activity_id) -> tuple:
    """Rotation ids start with the patch: 13230 -> 3.2, 14110 -> 4.1, 138520 -> 3.8."""
    s = str(activity_id)
    return int(s[1]), int(s[2])


def boss_rotations(table: list) -> list:
    """[{patch, activity, special, bosses: [names in stage order]}] for every regular rotation (era 1+), oldest first.

    One activity id = one rotation of 3 bosses; its first two digits after the leading 1 are the patch.
    Event reruns (isActivity) are left out; a patch's special rotation (boss sprite "sp...") is marked special.
    """
    rots = {}
    for r in sorted(table, key=lambda r: (rotation_patch(r["activityId"]), r["activityId"], r["stage"])):
        name = (r.get("name_en") or "").strip()
        if r.get("isActivity") or not name or int(r.get("version") or 0) < MIN_ERA:
            continue
        p = rotation_patch(r["activityId"])
        rot = rots.setdefault(r["activityId"], {"patch": f"{p[0]}.{p[1]}", "activity": r["activityId"], "special": False, "bosses": []})
        rot["bosses"].append(name)
        if r.get("stage") == 1 and (r.get("bossRushMainItemBossSprite") or "").startswith("sp"):
            rot["special"] = True
    return list(rots.values())


def load_rotations() -> list:
    rots = load_json(ROTATIONS_JSON, None)
    if rots is None:   # not fetched yet: use the cached stage table
        rots = boss_rotations(load_json(CACHE_DIR / "cn" / STAGE_FILE, []) or [])
    return rots


def fetch_bosses(offline: bool = False) -> list:
    """Build data/mane_bosses.json from the CN (and Global) stage tables and download each boss's art."""
    tables = {}
    for server in ("cn", "global"):
        path = CACHE_DIR / server / STAGE_FILE
        if not offline:
            body = http_get(f"{DATA_SOURCES[server]}/{STAGE_FILE}")
            if body:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
        tables[server] = load_json(path, []) or []
    on_global = {r.get("name_en") for r in tables["global"]}

    bosses = {}
    for r in sorted(tables["cn"], key=lambda r: (rotation_patch(r["activityId"]), r["activityId"], r["stage"])):
        if r.get("isActivity"):      # event reruns, not regular Mane's Bulletin rotations
            continue
        name = (r.get("name_en") or "").strip()
        patch = rotation_patch(r["activityId"])
        era = int(r.get("version") or 0)
        if not name or era < MIN_ERA or name in bosses:
            continue
        sprite = r.get("bossRushMainItemBossSprite") or ""
        bosses[name] = {
            "name": name, "name_cn": r.get("name", ""), "patch": f"{patch[0]}.{patch[1]}",
            "era": era, "special": sprite.startswith("sp"), "on_global": name in on_global, "sprite": sprite, "art": None,
        }

    bases = load_art_sources()["bases"]
    BOSS_ART_DIR.mkdir(parents=True, exist_ok=True)
    for b in bosses.values():
        if not b["sprite"]:
            continue
        dest = BOSS_ART_DIR / f"{b['sprite']}_02.png"
        if not dest.exists() and not offline:
            body = http_get(BOSS_ART_URL.format(sprite=b["sprite"], **bases))
            if body:
                dest.write_bytes(body)
                log(f"  boss art: {dest.name}")
        if dest.exists():
            b["art"] = dest.relative_to(SITE_DIR).as_posix()
    out = list(bosses.values())
    ROTATIONS_JSON.write_text(json.dumps(boss_rotations(tables["cn"]), ensure_ascii=False, indent=1), encoding="utf-8")
    BOSSES_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"Mane's Bulletin: {len(out)} bosses in eras {sorted({b['era'] for b in out})}"
        + (f"; not on Global yet: {', '.join(b['name'] for b in out if not b['on_global'])}" if any(not b['on_global'] for b in out) else ""))
    return out


def load_bosses() -> list:
    return load_json(BOSSES_JSON, []) or []


# --- mane.txt -----------------------------------------------------------------
# [Row name | icon character | note]        a carry (one row of the table)
# Boss name: score | A, B, C, D | note      that carry's best score on a boss (score in 万)

SECTION_RE = re.compile(r"^\[(.+)\]$")
ERA_RE = re.compile(r"^\[\[\s*Era\s+(\d+)\s*\]\]$", re.I)   # [[Era 2]]: the rows below belong to era 2
META_RE = re.compile(r"^([a-z_]+)\s*:\s*(.*)$")


def parse_mane(text: str):
    meta, rows, era = {}, [], None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = ERA_RE.match(line)
        if m:
            era = int(m.group(1))
            rows.append(None)   # placeholder: ends the meta section
            rows.pop()
            meta.setdefault("_era_seen", True)
            continue
        m = SECTION_RE.match(line)
        if m:
            parts = [p.strip() for p in m.group(1).split("|")]
            icons = [x.strip() for x in (parts[1] if len(parts) > 1 and parts[1] else parts[0]).split("+") if x.strip()]
            rows.append({"name": parts[0], "icon": icons[0], "icon2": icons[1] if len(icons) > 1 else None,
                         "note": unescape_note(parts[2]) if len(parts) > 2 else "", "cells": {}, "line": lineno, "era": era})
            continue
        if not rows and "_era_seen" not in meta:
            m = META_RE.match(line)
            if not m:
                raise ValueError(f"mane.txt line {lineno}: expected 'key: value' or a [Carry] header, got: {raw!r}")
            v = m.group(2).strip()
            if m.group(1) == "boss_desc":   # boss_desc: Boss name | your description (for the patch rankings page)
                name, _, desc = v.partition("|")
                meta.setdefault("boss_desc", {})[name.strip()] = unescape_note(desc.strip())
                continue
            meta[m.group(1)] = unescape_note(v) if m.group(1) in MULTILINE_META else v
            continue
        boss, sep, rest = line.partition(":")
        if not sep:
            raise ValueError(f"mane.txt line {lineno}: expected 'Boss: score | team', got: {raw!r}")
        parts = [p.strip() for p in rest.split("|")]
        score = parts[0].replace(",", "")
        try:
            float(score)
        except ValueError:
            raise ValueError(f"mane.txt line {lineno}: '{parts[0]}' is not a score") from None
        team = [n.strip() for n in parts[1].split(",")] if len(parts) > 1 and parts[1] else []
        team = [None if n in ("", "-") else n for n in team]
        rows[-1]["cells"][boss.strip()] = {"score": score, "team": team, "note": unescape_note(parts[2]) if len(parts) > 2 else "",
                                           "line": lineno}
    meta.pop("_era_seen", None)
    meta["bosses"] = [b.strip() for b in meta.get("bosses", "").split(";") if b.strip()] if isinstance(meta.get("bosses"), str) else []
    return meta, rows


def boss_era(name: str) -> int:
    b = next((x for x in load_bosses() if x["name"] == name), None)
    return (b or {}).get("era") or 1


def resolver(lookup: dict):
    def resolve(name: str):
        c, e = lookup.get(fold(name)) or lookup.get(name), 0
        if not c:
            m = EUPH_SUFFIX_RE.match(name)
            if m:
                c, e = lookup.get(fold(m.group(1))) or lookup.get(m.group(1)), int(m.group(2))
        if not c:
            hint = difflib.get_close_matches(fold(name), list(lookup), n=1)
            return None, f"unknown character '{name}'" + (f" (did you mean '{lookup[hint[0]]['name']}'?)" if hint else "")
        count = len(c.get("euphorias") or [])   # a plain name is the base form
        if e and not count:
            return None, f"{c['name']} has no euphoria (remove 'E{e}')"
        if e > count:
            return None, f"{c['name']} only has {count} euphoria{'s' if count > 1 else ''} (got 'E{e}')"
        return member_key(c["id"], e), None
    return resolve


def resolve_mane(meta: dict, rows: list, chars: list):
    """Names -> pick keys ("3003e2"). Returns (state, errors)."""
    resolve = resolver(make_lookup(chars, load_overrides()))
    known = {b["name"] for b in load_bosses()}
    errors = []
    bosses = list(meta.get("bosses") or [])
    for r in rows:
        for b in r["cells"]:
            if b not in bosses:
                bosses.append(b)
    for b in bosses:
        if known and b not in known:
            hint = difflib.get_close_matches(b, list(known), n=1)
            errors.append(f"unknown boss '{b}'" + (f" (did you mean '{hint[0]}'?)" if hint else ""))
    out_rows = []
    for r in rows:
        icon, err = resolve(r["icon"])
        icon2, err2 = resolve(r["icon2"]) if r.get("icon2") else (None, None)
        if err2:
            errors.append(f"line {r['line']}: {err2}")
        if err:
            errors.append(f"line {r['line']}: {err}")
        cells = {}
        for b, cell in r["cells"].items():
            team = []
            for n in cell["team"][:TEAM_SIZE]:
                k, err = resolve(n) if n else (None, None)
                if err:
                    errors.append(f"line {cell['line']}: {err}")
                team.append(k)
            if len(cell["team"]) > TEAM_SIZE:
                errors.append(f"line {cell['line']}: a team holds {TEAM_SIZE} characters")
            cells[b] = {"score": cell["score"], "team": team + [None] * (TEAM_SIZE - len(team)), "note": cell["note"]}
        by_era = {}
        for b, c in cells.items():
            by_era.setdefault(boss_era(b), {})[b] = c
        home = r.get("era") or (min(by_era) if by_era else 1)
        by_era.setdefault(home, {})
        for e in sorted(by_era):
            out_rows.append({"name": r["name"], "icon": icon, "icon2": icon2, "note": r["note"], "era": e, "cells": by_era[e]})
    m = {k: v for k, v in meta.items() if k != "bosses"}
    return {"meta": m, "bosses": bosses, "rows": out_rows}, errors


def load_mane(chars: list):
    text = MANE_TXT.read_text(encoding="utf-8") if MANE_TXT.exists() else ""
    meta, rows = parse_mane(text)
    return resolve_mane(meta, rows, chars)


def clean(s, banned: str = "") -> str:
    s = " ".join(str(s or "").split())
    for ch in banned:
        s = s.replace(ch, " ")
    return " ".join(s.split())


def name_writer(chars: list):
    by_id = {c["id"]: c for c in chars}
    latin_alias = {}
    for alias, cid in load_overrides().get("aliases", {}).items():
        if alias.isascii():
            latin_alias.setdefault(int(cid), alias)
    counts = {}
    for c in chars:
        counts[c["name"].casefold()] = counts.get(c["name"].casefold(), 0) + 1

    def ref(key, plain_e1: bool = False) -> str:
        cid, e = split_key(key)
        c = by_id.get(cid)
        if not c:
            raise ValueError(f"unknown character id {cid}")
        suffix = f" E{e}" if e and not (plain_e1 and e == 1) else ""
        n = c["name"]
        if not n.isascii() and cid in latin_alias:
            return latin_alias[cid] + suffix
        if counts[n.casefold()] > 1 or any(ch in n for ch in ",/|:[]#;"):
            return str(cid) + suffix
        return n + suffix
    return ref


def fmt_score(s) -> str:
    v = float(str(s).replace(",", ""))
    return (f"{v:.1f}".rstrip("0").rstrip(".")) if v != int(v) else str(int(v))


def serialize_mane(state: dict, chars: list, header: str) -> str:
    ref = name_writer(chars)
    meta = dict(state.get("meta") or {})
    bosses = [clean(b, ";:|") for b in state.get("bosses") or [] if clean(b, ";:|")]
    lines = [header, ""] if header else []
    meta["bosses"] = "; ".join(bosses)
    descs = meta.pop("boss_desc", None) or {}
    for k in [k for k in META_ORDER if k in meta] + [k for k in meta if k not in META_ORDER]:
        if not re.fullmatch(r"[a-z_]+", k) or isinstance(meta[k], dict):
            continue
        v = escape_note(meta[k]) if k in MULTILINE_META else clean(meta[k])
        if v:
            lines.append(f"{k}: {v}")
    # boss descriptions, in the bosses' order
    for name in sorted(descs, key=lambda n: (bosses.index(n) if n in bosses else len(bosses), n)):
        d, n = escape_note(descs[name]), clean(name, "|")
        if d and n:
            lines.append(f"boss_desc: {n} | {d}")
    rows = list(state.get("rows") or [])
    eras = sorted({int(r.get("era") or 1) for r in rows})
    ordered = []
    for e in eras:
        ordered.append(e)
        ordered += [r for r in rows if int(r.get("era") or 1) == e]
    for r in ordered:
        if isinstance(r, int):
            lines += ["", f"[[Era {r}]]"]
            continue
        if not r.get("icon"):
            continue   # a new row that has no character yet: not saved until one is picked
        icons = [ref(k) for k in (r["icon"], r.get("icon2")) if k]
        icon = " + ".join(icons)   # dual carry: "Centurion E2 + Shamane E2"
        # no custom name: the character's name (both names for a dual carry)
        name = clean(r.get("name"), "|[]") or " + ".join(EUPH_SUFFIX_RE.sub(r"\1", i) for i in icons)
        note = escape_note(r.get("note"))
        head = name + (f" | {icon}" if icon != name or note else "") + (f" | {note}" if note else "")
        lines += ["", f"[{head}]"]
        for b in bosses:
            if boss_era(b) != int(r.get("era") or 1):
                continue
            cell = (r.get("cells") or {}).get(b)
            if not cell or str(cell.get("score", "")).strip() == "":
                continue
            team = list(cell.get("team") or [])[:TEAM_SIZE]
            while team and not team[-1]:
                team.pop()
            body = ", ".join(ref(k) if k else "-" for k in team)
            note = escape_note(cell.get("note"))
            lines.append(f"{b}: {fmt_score(cell['score'])} | {body}" + (f" | {note}" if note else ""))
    return "\n".join(lines).lstrip("\n") + "\n"


def header_comments(text: str) -> str:
    out = []
    for line in text.splitlines():
        if line.strip().startswith("#") or (not line.strip() and out):
            out.append(line)
        elif not line.strip():
            continue
        else:
            break
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


def era_labels() -> list:
    """[{era, label}] for every era in the boss list, e.g. "Era 1 · 3.2–4.0", "Era 2 · 4.1+"."""
    cat = load_bosses()
    eras = sorted({b.get("era") or 1 for b in cat})
    out = []
    for e in eras:
        ps = sorted((b["patch"] for b in cat if (b.get("era") or 1) == e and b.get("patch")), key=lambda p: tuple(map(int, p.split("."))))
        rng = (f"{ps[0]}+" if e == eras[-1] else f"{ps[0]}–{ps[-1]}") if ps else ""
        out.append({"era": e, "label": f"Era {e}" + (f" · {rng}" if rng else "")})
    return out


# --- page ---------------------------------------------------------------------

def build() -> int:
    chars = load_json(CHARACTERS_JSON) or []
    if not chars:
        print("data/characters.json missing; run scripts/update.py first", file=sys.stderr)
        return 1
    if not MANE_TXT.exists():
        log("mane.txt not found; skipping the scores page")
        return 0
    try:
        state, errors = load_mane(chars)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    if errors:
        print("mane.txt has problems:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1
    manifest = load_json(ART_MANIFEST_JSON, {}) or {}
    tile_kind = load_art_sources()["site"]["tile"]
    by_id = {c["id"]: c for c in chars}
    catalog = {b["name"]: b for b in load_bosses()}
    up = "../"   # the page lives in docs/mane/

    tiers_meta = {}
    try:
        tiers_meta, _ = parse_tiers(TIERS_TXT.read_text(encoding="utf-8")) if TIERS_TXT.exists() else ({}, [])
    except ValueError:
        pass
    gp = tiers_meta.get("global_patch")   # set in the team editor ("Global is on"); shared by both pages

    used = {r["icon"] for r in state["rows"]} | {r["icon2"] for r in state["rows"] if r.get("icon2")} | {k for r in state["rows"] for c in r["cells"].values() for k in c["team"] if k}
    pchars = {}
    for key in sorted(k for k in used if k):
        cid, e = split_key(key)
        c = by_id[cid]
        eu = next((x for x in c.get("euphorias") or [] if x["e"] == e), None)
        art = manifest.get(str(cid), {}).get(tile_kind)
        pchars[key] = {
            "name": c["name"], "cn_only": c.get("cn_only", False) and ahead_of_global(c.get("patch"), gp), "patch": c.get("patch"),
            "e": e, "e_new": bool(eu and eu["new"] and ahead_of_global(eu["patch"], gp)),
            "e_patch": eu["patch"] if eu and eu["new"] and ahead_of_global(eu["patch"], gp) else None,
            "stars": c["stars"], "afflatus": c["afflatus"], "tile": up + art if art else None,
        }
    bosses = []
    for name in state["bosses"]:
        b = catalog.get(name, {"name": name})
        bosses.append({"name": name, "patch": b.get("patch"), "on_global": b.get("on_global", True) or not ahead_of_global(b.get("patch"), gp),
                       "era": b.get("era") or 1,
                       "art": up + b["art"] if b.get("art") else None})
    idx = {b: i for i, b in enumerate(state["bosses"])}
    rows = [{"name": r["name"], "icon": r["icon"], "icon2": r.get("icon2"), "note": r["note"], "era": r["era"],
             "cells": {str(idx[b]): {"s": float(c["score"]), "t": c["team"], "n": c["note"]} for b, c in r["cells"].items()}}
            for r in state["rows"]]
    meta = state["meta"]
    blackout = meta.get("blackout_cn", tiers_meta.get("blackout_cn", "no"))
    payload = {
        "title": meta.get("title") or DEFAULT_TITLE,
        "rules": meta.get("rules", ""), "disclaimer": meta.get("disclaimer", ""),
        "updated": meta.get("updated") or dt.date.today().isoformat(),
        "blackout_cn": str(blackout).lower() in ("yes", "true", "1"),
        "bosses": bosses, "rows": rows, "eras": era_labels(), "chars": pchars, "team_size": TEAM_SIZE,
        "afflatus_icons": {p.stem: up + p.relative_to(SITE_DIR).as_posix() for p in sorted(AFFLATUS_ICON_DIR.glob("*.png"))},
    }
    data_js = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = TEMPLATE.read_text(encoding="utf-8").replace("__TITLE__", html.escape(payload["title"])).replace("__DATA__", data_js)
    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(page, encoding="utf-8", newline="\n")
    n = sum(len(r["cells"]) for r in rows)
    log(f"Built docs/mane/index.html: {len(rows)} carries, {len(bosses)} bosses, {n} scores.")
    missing = [b["name"] for b in bosses if not b["art"]]
    if missing:
        log("No boss art yet for: " + ", ".join(missing) + "  (run scripts/mane.py --fetch)")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fetch", action="store_true", help="refresh the boss list and boss art first")
    ap.add_argument("--offline", action="store_true", help="with --fetch: use cached tables only")
    args = ap.parse_args()
    if args.fetch:
        fetch_bosses(args.offline)
    sys.exit(build())
