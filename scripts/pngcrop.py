"""Crop regions out of a PNG sprite sheet.

Uses Pillow when it's installed; otherwise falls back to a small pure-Python
PNG reader/writer (8-bit RGB/RGBA, non-interlaced, which is what the game's
atlas sheets are). Each crop is padded to a centered square.
"""
from __future__ import annotations

import io
import struct
import zlib


def crop_square_pngs(sheet: bytes, boxes: dict[str, list[int]]) -> dict[str, bytes]:
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return _crop_pure(sheet, boxes)
    img = Image.open(io.BytesIO(sheet)).convert("RGBA")
    out = {}
    for name, (x, y, w, h) in boxes.items():
        side = max(w, h)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(img.crop((x, y, x + w, y + h)), ((side - w) // 2, (side - h) // 2))
        buf = io.BytesIO()
        canvas.save(buf, "PNG", optimize=True)
        out[name] = buf.getvalue()
    return out


# --- pure-Python fallback ---------------------------------------------------

def _read_png(data: bytes, max_row: int):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, width = 8, [], 0
    color_type = bit_depth = interlace = None
    while pos < len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, _h, bit_depth, color_type, _c, _f, interlace = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat.append(chunk)
        elif ctype == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6) or interlace:
        raise ValueError("unsupported PNG format; install Pillow (pip install pillow)")
    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    raw = zlib.decompressobj().decompress(b"".join(idat), (stride + 1) * (max_row + 1))
    rows, prev = [], bytearray(stride)
    for r in range(max_row + 1):
        start = r * (stride + 1)
        ftype, line = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        if ftype == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif ftype == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif ftype == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(line)
        prev = line
    return rows, bpp


def _write_png(width: int, height: int, rgba_rows: list[bytes]) -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(r) for r in rgba_rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _crop_pure(sheet: bytes, boxes: dict[str, list[int]]) -> dict[str, bytes]:
    max_row = max(y + h for _x, y, _w, h in boxes.values())
    rows, bpp = _read_png(sheet, max_row)
    out = {}
    for name, (x, y, w, h) in boxes.items():
        side = max(w, h)
        ox, oy = (side - w) // 2, (side - h) // 2
        canvas = [bytearray(side * 4) for _ in range(side)]
        for j in range(h):
            src = rows[y + j]
            for i in range(w):
                p = (x + i) * bpp
                px = src[p:p + bpp] + (b"\xff" if bpp == 3 else b"")
                q = (ox + i) * 4
                canvas[oy + j][q:q + 4] = px
        out[name] = _write_png(side, side, canvas)
    return out
