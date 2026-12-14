"""Patch rankings for Mane's Bulletin: one newspaper-style page per patch.

  python scripts/mane_export.py 4.0      # writes cache/mane_patch/4.0/index.html (not published)

Each patch's Mane's Bulletin rotation has three bosses (data/mane_rotations.json, from the CN stage table).
Every carry in mane.txt with a score on any of them is ranked by the total of its best scores on those
bosses, like the main page's Total column. The Mane Score Editor's "Export Patch Rankings" button runs this.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import sys

from build_site import split_key
from common import ART_MANIFEST_JSON, CHARACTERS_JSON, ROOT, load_art_sources, load_json, log
import mane

TEMPLATE = ROOT / "scripts" / "mane_patch_template.html"
TEXTS_JSON = ROOT / "mane_export.json"   # per patch: your additional credits (boss descriptions live in mane.txt)
# Editor-only: pages go to cache/ (not published) and the editor serves them at /mane-patch/<patch>/
OUT_DIR = ROOT / "cache" / "mane_patch"
UP = "/"   # the editor serves docs/ at its root


def patch_key(p: str) -> tuple:
    return tuple(int(x) for x in str(p).split("."))


def patches() -> list:
    """Patches that have a regular boss rotation, newest first: [{patch, bosses}]."""
    seen, out = set(), []
    for r in sorted(mane.load_rotations(), key=lambda r: patch_key(r["patch"]), reverse=True):
        if r["special"] or r["patch"] in seen:
            continue
        seen.add(r["patch"])
        out.append({"patch": r["patch"], "bosses": r["bosses"]})
    return out


def load_texts() -> dict:
    t = load_json(TEXTS_JSON, {}) or {}
    return {"bosses": dict(t.get("bosses") or {}), "patches": dict(t.get("patches") or {})}


def save_texts(texts: dict) -> None:
    """Merge the editor's fields into mane_export.json (empty fields are removed)."""
    cur = load_texts()
    for name, desc in (texts.get("bosses") or {}).items():
        desc = str(desc or "").strip()
        if desc:
            cur["bosses"][name] = desc
        else:
            cur["bosses"].pop(name, None)
    for patch, fields in (texts.get("patches") or {}).items():
        f = {k: str(v or "").strip() for k, v in (fields or {}).items() if k == "credits" and str(v or "").strip()}
        if f:
            cur["patches"][patch] = f
        else:
            cur["patches"].pop(patch, None)
    TEXTS_JSON.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def para(text) -> str:
    """Plain text with blank-line paragraphs and line breaks -> HTML."""
    out = []
    for p in str(text or "").replace("\r", "").split("\n\n"):
        if p.strip():
            out.append("<p>" + esc(p.strip()).replace("\n", "<br>") + "</p>")
    return "".join(out)


def M(v: float) -> str:
    return f"{v / 100:.2f}M"   # scores are stored in units of 10,000


def esc(s) -> str:
    return html.escape(str(s or ""), quote=True)


def export(patch: str) -> str:
    """Build the page for one patch. Returns its URL path in the editor (e.g. "mane-patch/4.0/")."""
    rot = next((r for r in patches() if r["patch"] == patch), None)
    if not rot:
        raise ValueError(f"no Mane's Bulletin rotation found for patch {patch}")
    chars = load_json(CHARACTERS_JSON) or []
    state, errors = mane.load_mane(chars)
    if errors:
        raise ValueError("mane.txt has problems: " + "; ".join(errors))
    by_id = {c["id"]: c for c in chars}
    manifest = load_json(ART_MANIFEST_JSON, {}) or {}
    tile_kind = load_art_sources()["site"]["tile"]
    catalog = {b["name"]: b for b in mane.load_bosses()}
    bosses = rot["bosses"]
    texts = load_texts()

    def name_of(key) -> str:
        if not key:
            return ""
        cid, e = split_key(key)
        return by_id[cid]["name"] + (f" E{e}" if e else "")

    def portrait(key) -> str:
        if not key:
            return ""
        art = manifest.get(str(split_key(key)[0]), {}).get(tile_kind)
        return f'<img src="{UP}{esc(art)}" alt="">' if art else ""

    # rank every carry with a score on this patch's bosses by its total
    ranked = []
    for r in state["rows"]:
        cells = {b: r["cells"][b] for b in bosses if b in r["cells"]}
        if not cells:
            continue
        total = sum(float(c["score"]) for c in cells.values())
        name = r["name"] or " + ".join(by_id[split_key(k)[0]]["name"] for k in (r["icon"], r.get("icon2")) if k)
        ranked.append({"row": r, "cells": cells, "total": total, "name": name})
    ranked.sort(key=lambda x: -x["total"])
    if not ranked:
        raise ValueError(f"no scores yet on patch {patch}'s bosses ({', '.join(bosses)})")

    notes = []   # footnotes, numbered in reading order
    def mark(text) -> str:
        if not text:
            return ""
        text = text.replace("\\n", " ")
        if text not in notes:
            notes.append(text)
        return f'<sup class="fn">{notes.index(text) + 1}</sup>'

    # medals: the top 3 distinct scores on each boss get gold, silver and bronze (ties share a medal)
    medal_of = {}
    for b in bosses:
        top3 = sorted({float(x["cells"][b]["score"]) for x in ranked if b in x["cells"]}, reverse=True)[:3]
        medal_of[b] = {s: i + 1 for i, s in enumerate(top3)}
    MEDALS = {1: ("gold", "Best score on this boss"), 2: ("silver", "Second-best score on this boss"), 3: ("bronze", "Third-best score on this boss")}

    def mini(key) -> str:   # a teammate's portrait, with their euphoria
        if not key:
            return ""
        art = manifest.get(str(split_key(key)[0]), {}).get(tile_kind)
        e = split_key(key)[1]
        img = f'<img src="{UP}{esc(art)}" alt="">' if art else ""
        tag = f'<i>E{e}</i>' if e else ""
        return f'<span class="mate" title="{esc(name_of(key))}">{img}{tag}</span>'
    rows_html, rank, prev = [], 0, None
    for i, x in enumerate(ranked):
        if x["total"] != prev:
            rank, prev = i + 1, x["total"]
        r = x["row"]
        faces = portrait(r["icon"]) + portrait(r.get("icon2"))
        cells = []
        for b in bosses:
            c = x["cells"].get(b)
            if not c:
                cells.append('<td class="score none">—</td>')
                continue
            s = float(c["score"])
            team = "".join(mini(k) for k in c["team"] if k)
            md = medal_of[b].get(s)
            medal = f'<span class="medal {MEDALS[md][0]}" title="{MEDALS[md][1]}">{md}</span>' if md else ""
            cells.append(f'<td class="score">{medal}<b>{M(s)}</b>{mark(c["note"])}<span class="team">{team}</span></td>')
        part = '<span class="part">partial</span>' if len(x["cells"]) < len(bosses) else ""
        first = ' class="first"' if rank == 1 else ""
        duo = " duo" if r.get("icon2") else ""
        rows_html.append(
            f'<tr{first}><td class="rank">{rank}</td>'
            f'<td class="carry"><span class="cw"><span class="faces{duo}">{faces}</span>'
            f'<span class="nm">{esc(x["name"])}{mark(r["note"])}</span></span></td>'
            + "".join(cells)
            + f'<td class="total"><b>{M(x["total"])}</b>{part}</td></tr>')

    figs = []
    for b in bosses:
        art = (catalog.get(b) or {}).get("art")
        img = f'<img src="{UP}{esc(art)}" alt="">' if art else '<div class="noart"></div>'
        new = (catalog.get(b) or {}).get("patch") == patch
        tag = "<em>New this patch</em>" if new else ""
        desc = para(state["meta"].get("boss_desc", {}).get(b) or texts["bosses"].get(b))
        desc_html = f'<div class="desc">{desc}</div>' if desc else ""
        figs.append(f'<figure>{img}<figcaption>{esc(b)}{tag}</figcaption>{desc_html}</figure>')

    meta = state["meta"]
    mine = texts["patches"].get(patch, {})
    more = para(mine.get("credits"))   # this patch's additional credits: a section under the masthead
    notes_html = '<ol class="notes">' + "".join(f"<li>{esc(n)}</li>" for n in notes) + "</ol>" if notes else ""
    disc = esc(meta.get("disclaimer", "")).replace("\\n", "<br>").replace("\n", "<br>")
    disc_html = f'<p class="disclaimer">{disc}</p>' if disc else ""
    rules = esc(meta.get("rules", "")).replace("\\n", "<br>").replace("\n", "<br>")   # the Mane page's rules
    rules_html = f'<p class="rules">{rules}</p>' if rules else ""   # the Mane page's disclaimer: credits for the scores
    heads = "".join(f'<th class="score">{esc(b)}</th>' for b in bosses)
    updated = meta.get("updated") or dt.date.today().isoformat()
    body = f"""
<header class="masthead">
  <div class="ears"><span>Patch {esc(patch)} Edition</span><span>P0 High Scores</span></div>
  <h1 class="nameplate">The Mane's Bulletin</h1>
  <div class="dateline"><span>Reverse: 1999</span><span>Rankings for Patch {esc(patch)}</span><span>Updated {esc(updated)}</span></div>
</header>
<section class="about">
  {f'<div class="how"><h3>Rules</h3>{rules_html}</div>' if rules_html else ""}
  {f'<div class="credits"><h3>Credits &amp; Disclaimer</h3>{disc_html}</div>' if disc_html else ""}
  <p class="rights">Reverse: 1999 and all related artwork belong to Bluepoch. This is an unofficial fan site.</p>
</section>
<section class="bosses">{"".join(figs)}</section>
<table class="ranks">
  <colgroup><col class="c-rank"><col class="c-carry">{"".join('<col class="c-boss">' for _ in bosses)}<col class="c-total"></colgroup>
  <thead><tr><th class="rank">No.</th><th class="carry">Main Carry</th>{heads}<th class="total">Total</th></tr></thead>
  <tbody>{"".join(reversed(rows_html))}</tbody>
</table>
{f'<footer class="foot">{notes_html and "<h3>Notes</h3>" + notes_html}{more and "<h3>Additional Credits</h3><div class=extra>" + more + "</div>"}</footer>' if notes_html or more else ""}"""
    title = f"Patch {patch} Rankings · The Mane's Bulletin"
    page = TEMPLATE.read_text(encoding="utf-8").replace("__TITLE__", esc(title)).replace("__BODY__", body)
    out = OUT_DIR / patch / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8", newline="\n")
    log(f"Built cache/mane_patch/{patch}/index.html (editor only, /mane-patch/{patch}/): {len(ranked)} carries on {', '.join(bosses)}.")
    return f"mane-patch/{patch}/"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("patch", help='e.g. "4.0"')
    try:
        export(ap.parse_args().patch)
    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
