"""Local team editor: create, edit, reorder and delete teams in your browser.

  py scripts\\editor.py            (Windows)
  python3 scripts/editor.py      (macOS / Linux)

Opens http://127.0.0.1:<port>/editor. Every change autosaves: tiers.txt is
rewritten (your comment header at the top is kept) and docs/index.html rebuilt.
tiers.txt as it was when the editor started is kept in cache/tiers.backup.txt. The server only
listens on your own machine; stop it with Ctrl+C. Commit and push afterwards
to publish.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from build_site import (
    AFFLATUS_ICON_DIR, TEAM_SIZE, ahead_of_global, escape_note, make_lookup, member_key, parse_tiers, resolve_tiers, split_key,
)
from common import (
    ART_MANIFEST_JSON, CHARACTERS_JSON, SITE_DIR, TIERS_TXT, load_art_sources,
    load_json, load_overrides,
)

HERE = Path(__file__).resolve().parent
EDITOR_HTML = HERE / "editor.html"
MANE_EDITOR_HTML = HERE / "mane_editor.html"
ROTATION_EDITOR_HTML = HERE / "rotation_editor.html"
# Python only reads its code at startup; if these change while the editor runs,
# the page shows a "restart the editor" banner instead of silently running old code.
CODE_FILES = [HERE / n for n in ("editor.py", "build_site.py", "common.py", "fetch_data.py", "mane.py", "mane_export.py", "rotations.py")]
STARTED_WITH = {p: p.stat().st_mtime for p in CODE_FILES if p.exists()}


def code_changed() -> bool:
    return any(p.exists() and p.stat().st_mtime != m for p, m in STARTED_WITH.items())
def _token() -> str:
    # kept across restarts so an open editor tab can keep saving after you restart the server
    path = Path(__file__).resolve().parent.parent / "cache" / "editor.token"
    try:
        t = path.read_text(encoding="utf-8").strip()
        if len(t) >= 24:
            return t
    except OSError:
        pass
    t = secrets.token_urlsafe(24)
    path.parent.mkdir(exist_ok=True)
    path.write_text(t, encoding="utf-8")
    return t


TOKEN = _token()
HEX_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")
META_ORDER = ["title", "patch", "global_patch", "blackout_cn", "updated"]
DROPPED_META = {"subtitle", "intro", "show_roster"}  # no longer used by the site


class Conflict(Exception):
    """The file changed since this tab loaded it (another tab, a hand edit, or an agent)."""


def file_version(path) -> str:
    try:
        return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def check_version(payload: dict, path, label: str) -> None:
    sent = payload.get("version")
    if sent is not None and sent != file_version(path):
        raise Conflict(f"{label} was changed outside this tab (another editor tab, a hand edit, or an update). "
                       "Reload the page to get the latest version; the change you just made in this tab was not saved.")


# --- reading ------------------------------------------------------------------

def load_state() -> dict:
    chars = load_json(CHARACTERS_JSON) or []
    if not chars:
        raise RuntimeError("data/characters.json missing; run scripts/update.py first")
    manifest = load_json(ART_MANIFEST_JSON, {}) or {}
    site = load_art_sources()["site"]
    text = TIERS_TXT.read_text(encoding="utf-8") if TIERS_TXT.exists() else ""
    meta, tiers = parse_tiers(text)
    _placed, errors = resolve_tiers(tiers, make_lookup(chars, load_overrides()))
    used = {split_key(k)[0] for t in tiers for tm in t["teams"] for s in tm["slots"] for k in s}

    # One pick per character, or one per euphoria for characters that have them ("Druvis III E1", "... E2").
    picks = {}
    for c in chars:
        if not (c["released"] or c["id"] in used):
            continue
        base = {
            "name": c["name"], "name_cn": c.get("name_cn", ""), "cn_only": c.get("cn_only", False) and ahead_of_global(c.get("patch"), meta.get("global_patch")), "patch": c.get("patch"),
            "stars": c["stars"], "afflatus": c["afflatus"], "order": c.get("order"),
            "released": c["released"], "placeholder": bool(c.get("placeholder")),
            "tile": manifest.get(str(c["id"]), {}).get(site["tile"]),
        }
        # the base form, then each euphoria as its own pick ("Druvis III", "Druvis III E1", "Druvis III E2")
        for eu in [{"e": 0, "new": False, "patch": None}] + (c.get("euphorias") or []):
            new = bool(eu["new"]) and ahead_of_global(eu["patch"], meta.get("global_patch"))
            picks[member_key(c["id"], eu["e"])] = {**base, "e": eu["e"], "e_new": new, "e_patch": eu["patch"] if new else None}
    return {
        "meta": meta,
        "tiers": tiers,
        "warnings": errors,
        "version": file_version(TIERS_TXT),
        "restart_needed": code_changed(),
        "team_size": TEAM_SIZE,
        "chars": picks,
        "afflatus_icons": {p.stem: p.relative_to(SITE_DIR).as_posix() for p in sorted(AFFLATUS_ICON_DIR.glob("*.png"))},
    }


# --- writing ------------------------------------------------------------------

def clean(s, banned: str = "") -> str:
    s = " ".join(str(s or "").split())  # no newlines, collapse spaces
    for ch in banned:
        s = s.replace(ch, " ")
    return " ".join(s.split())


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


def serialize(meta: dict, tiers: list, chars: list, header: str) -> str:
    by_id = {c["id"]: c for c in chars}
    # prefer a Latin-script alias (e.g. "Zima") over a non-Latin official name when writing
    latin_alias = {}
    for alias, cid in load_overrides().get("aliases", {}).items():
        if alias.isascii():
            latin_alias.setdefault(int(cid), alias)
    names = {}
    for c in chars:
        names.setdefault(c["name"].casefold(), []).append(c["id"])

    def ref(key) -> str:
        cid, e = split_key(key)
        suffix = f" E{e}" if e else ""
        c = by_id.get(cid)
        if not c:
            raise ValueError(f"unknown character id {cid}")
        n = c["name"]
        if not n.isascii() and c["id"] in latin_alias:
            return latin_alias[c["id"]] + suffix
        # fall back to the id if the name is ambiguous or contains syntax characters
        if len(names[n.casefold()]) > 1 or any(ch in n for ch in ",/|:[]#"):
            return str(c["id"]) + suffix
        return n + suffix

    lines = [header, ""] if header else []
    keys = [k for k in META_ORDER if k in meta] + [k for k in meta if k not in META_ORDER]
    for k in keys:
        if not re.fullmatch(r"[a-z_]+", k) or k in DROPPED_META:
            continue
        v = clean(meta[k])
        if v:
            lines.append(f"{k}: {v}")
    for t in tiers:
        label = clean(t.get("label"), "|[]") or "?"
        color = t.get("color", "")
        color = color if HEX_RE.match(color or "") else ""
        desc = clean(t.get("desc"), "|[]")
        head = label + (f" | {color}" if color or desc else "") + (f" | {desc}" if desc else "")
        lines += ["", f"[{head}]"]
        for tm in t.get("teams", []):
            slots = [[ref(i) for i in slot] for slot in tm.get("slots", [])]
            while slots and not slots[-1]:  # trailing empty slots needn't be written
                slots.pop()
            if not slots:
                continue
            body = ", ".join(" / ".join(s) if s else "-" for s in slots)  # "-" keeps an empty slot's position
            name = clean(tm.get("name"), ":,/|")
            note = escape_note(tm.get("note"))  # keeps line breaks as \n
            # a name-less team whose first member looks like "x: y" would be misread; ids avoid that
            lines.append((f"{name}: " if name else "") + body + (f" | {note}" if note else ""))
    return "\n".join(lines).lstrip("\n") + "\n"


def save_state(payload: dict) -> dict:
    chars = load_json(CHARACTERS_JSON) or []
    check_version(payload, TIERS_TXT, "tiers.txt")
    old = TIERS_TXT.read_text(encoding="utf-8") if TIERS_TXT.exists() else ""
    payload.setdefault("meta", {})["updated"] = __import__("datetime").date.today().isoformat()  # local date of the last edit
    text = serialize(payload.get("meta", {}), payload.get("tiers", []), chars, header_comments(old))
    # round-trip check before touching the file
    meta, tiers = parse_tiers(text)
    _p, errors = resolve_tiers(tiers, make_lookup(chars, load_overrides()))
    for t in tiers:
        for tm in t["teams"]:
            if len(tm["slots"]) > TEAM_SIZE:
                errors.append(f"a team in tier {t['label']} has more than {TEAM_SIZE} characters")
    if errors:
        raise ValueError("; ".join(errors))
    TIERS_TXT.write_text(text, encoding="utf-8", newline="\n")
    build = subprocess.run([sys.executable, str(HERE / "build_site.py")], capture_output=True, text=True)
    # the scores page also reads tiers.txt (the "Global is on" patch, the black-out default), so rebuild it too
    mane = subprocess.run([sys.executable, str(HERE / "mane.py")], capture_output=True, text=True)
    log = "\n".join(x for x in ((build.stdout + build.stderr).strip(), (mane.stdout + mane.stderr).strip()) if x)
    return {"ok": build.returncode == 0 and mane.returncode == 0, "build_log": log, "restart_needed": code_changed(),
            "version": file_version(TIERS_TXT)}


# --- Mane's Bulletin scores (mane.txt) ------------------------------------------

def load_mane_state() -> dict:
    import mane
    base = load_state()  # characters for the picker, afflatus icons
    chars = load_json(CHARACTERS_JSON) or []
    state, errors = mane.load_mane(chars)
    return {
        **state, "warnings": errors, "restart_needed": code_changed(), "team_size": mane.TEAM_SIZE,
        "version": file_version(mane.MANE_TXT),
        "chars": base["chars"], "afflatus_icons": base["afflatus_icons"], "catalog": mane.load_bosses(),
        "patches": __import__("mane_export").patches(), "export_texts": __import__("mane_export").load_texts(),
    }


def export_patch(payload: dict) -> dict:
    """Build the newspaper-style rankings page for one patch (cache/mane_patch/<patch>/, editor only) and return its URL."""
    import mane_export
    if isinstance(payload.get("texts"), dict):
        mane_export.save_texts(payload["texts"])
    return {"ok": True, "url": "/" + mane_export.export(str(payload.get("patch") or "")), "texts": mane_export.load_texts()}


def save_mane_state(payload: dict) -> dict:
    import mane
    chars = load_json(CHARACTERS_JSON) or []
    check_version(payload, mane.MANE_TXT, "mane.txt")
    old = mane.MANE_TXT.read_text(encoding="utf-8") if mane.MANE_TXT.exists() else ""
    payload.setdefault("meta", {})["updated"] = __import__("datetime").date.today().isoformat()
    text = mane.serialize_mane(payload, chars, mane.header_comments(old))
    meta, rows = mane.parse_mane(text)  # round-trip check before touching the file
    _state, errors = mane.resolve_mane(meta, rows, chars)
    if errors:
        raise ValueError("; ".join(errors))
    mane.MANE_TXT.write_text(text, encoding="utf-8", newline="\n")
    build = subprocess.run([sys.executable, str(HERE / "mane.py")], capture_output=True, text=True)
    return {"ok": build.returncode == 0, "build_log": (build.stdout + build.stderr).strip(), "restart_needed": code_changed(),
            "version": file_version(mane.MANE_TXT)}


# --- skill rotations (rotations.json) -----------------------------------------------

def load_rotation_state() -> dict:
    import rotations
    base = load_state()  # characters for the member picker
    catalog = rotations.load_catalog() or rotations.build_catalog()
    return {
        "data": rotations.load_rotations(), "version": file_version(rotations.ROT_JSON), "restart_needed": code_changed(),
        "chars": base["chars"], "afflatus_icons": base["afflatus_icons"],
        "catalog": {k: v for k, v in catalog.items() if k == rotations.AP_CHAR or any(p.split("e")[0] == k for p in base["chars"])},
        "markers": rotations.markers(), "tags": rotations.TAGS, "copy_cards": sorted(rotations.COPY_CARDS),
    }


def save_rotation_state(payload: dict) -> dict:
    import rotations
    check_version(payload, rotations.ROT_JSON, "rotations.json")
    data, errors = rotations.clean_rotations(payload.get("data") or {}, rotations.load_catalog())
    if errors:
        raise ValueError("; ".join(errors))
    data["updated"] = __import__("datetime").date.today().isoformat()
    rotations.stamp_updated(data, rotations.load_rotations(), data["updated"])
    rotations.ROT_JSON.write_text(rotations.dump_rotations(data), encoding="utf-8", newline="\n")
    build = subprocess.run([sys.executable, str(HERE / "rotations.py")], capture_output=True, text=True)
    return {"ok": build.returncode == 0, "build_log": (build.stdout + build.stderr).strip(), "restart_needed": code_changed(),
            "version": file_version(rotations.ROT_JSON)}


# --- server -------------------------------------------------------------------

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(SITE_DIR), **kw)

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _json(self, obj, status=HTTPStatus.OK):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-Editor-Token", ""), TOKEN)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/editor", "/editor/", "/mane-editor", "/mane-editor/", "/rotation-editor", "/rotation-editor/"):
            page = MANE_EDITOR_HTML if path.startswith("/mane") else ROTATION_EDITOR_HTML if path.startswith("/rotation") else EDITOR_HTML
            body = page.read_text(encoding="utf-8").replace("__TOKEN__", TOKEN).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/mane-patch/"):   # patch rankings pages: editor only, never published (cache/mane_patch/)
            import mane_export
            parts = [p for p in path.split("/") if p][1:]
            f = mane_export.OUT_DIR.joinpath(*parts) if parts else None
            if f and f.is_dir():
                f = f / "index.html"
            if not f or not f.is_file() or mane_export.OUT_DIR.resolve() not in f.resolve().parents:
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            body = f.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/mane/state":
            if not self._authorized():
                return self._json({"error": "forbidden"}, HTTPStatus.FORBIDDEN)
            try:
                return self._json(load_mane_state())
            except Exception as e:  # noqa: BLE001
                return self._json({"error": str(e)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        if path == "/api/rotations/state":
            if not self._authorized():
                return self._json({"error": "forbidden"}, HTTPStatus.FORBIDDEN)
            try:
                return self._json(load_rotation_state())
            except Exception as e:  # noqa: BLE001
                return self._json({"error": str(e)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        if path == "/api/state":
            if not self._authorized():
                return self._json({"error": "forbidden"}, HTTPStatus.FORBIDDEN)
            try:
                return self._json(load_state())
            except Exception as e:  # noqa: BLE001
                return self._json({"error": str(e)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        return super().do_GET()

    def do_POST(self):
        if self.path not in ("/api/save", "/api/mane/save", "/api/rotations/save", "/api/mane/export"):
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        if not self._authorized():
            return self._json({"error": "forbidden"}, HTTPStatus.FORBIDDEN)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            save = {"/api/mane/save": save_mane_state, "/api/rotations/save": save_rotation_state, "/api/mane/export": export_patch}.get(self.path, save_state)
            return self._json(save(payload))
        except Conflict as e:
            return self._json({"ok": False, "error": str(e)}, HTTPStatus.CONFLICT)
        except Exception as e:  # noqa: BLE001
            return self._json({"ok": False, "error": str(e)}, HTTPStatus.BAD_REQUEST)


# On macOS/Linux, reuse the port right after a restart (old connections linger briefly).
# Not on Windows, where SO_REUSEADDR would let two editors share one port.
REUSE = os.name != "nt"


class Server(ThreadingHTTPServer):
    allow_reuse_address = REUSE


def free_port(preferred: int) -> int:
    for port in [preferred] + list(range(preferred + 1, preferred + 20)):
        with socket.socket() as s:
            if REUSE:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8199)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    load_state()  # fail fast with a clear message
    # every change autosaves, so keep one copy of tiers.txt as it was before this session
    if TIERS_TXT.exists():
        backup = TIERS_TXT.parent / "cache" / "tiers.backup.txt"
        backup.parent.mkdir(exist_ok=True)
        backup.write_text(TIERS_TXT.read_text(encoding="utf-8"), encoding="utf-8")
    mane_txt = TIERS_TXT.parent / "mane.txt"
    if mane_txt.exists():
        (TIERS_TXT.parent / "cache" / "mane.backup.txt").write_text(mane_txt.read_text(encoding="utf-8"), encoding="utf-8")
    rot_json = TIERS_TXT.parent / "rotations.json"
    if rot_json.exists():
        (TIERS_TXT.parent / "cache" / "rotations.backup.json").write_text(rot_json.read_text(encoding="utf-8"), encoding="utf-8")
    server = Server(("127.0.0.1", free_port(args.port)), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/editor"
    print(f"Team tier list editor: {url}\nMane score editor:     {url.replace('/editor', '/mane-editor')}\n"
          f"Rotation editor:       {url.replace('/editor', '/rotation-editor')}\nPress Ctrl+C to stop.", flush=True)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
