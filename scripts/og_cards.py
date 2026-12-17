#!/usr/bin/env python3
"""Dynamic 1200x630 PNG OpenGraph social card renderer for Venture News.

Uses Pillow (PIL) with system TrueType fonts and a thread-safe 20-minute TTL
in-memory LRU cache. Gracefully degrades if PIL is unavailable.
"""

from __future__ import annotations

import io
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Optional

try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PIL = True
except Exception:
    HAS_PIL = False

W, H = 1200, 630
CACHE_TTL = 1200.0
CACHE_MAX = 128

_CACHE_LOCK = threading.Lock()
_CACHE: "OrderedDict[str, tuple[float, bytes]]" = OrderedDict()

_BOLD_PATHS = [
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]
_REG_PATHS = [
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]
_FONT_CACHE: dict[tuple[bool, int], Any] = {}


def _font(size: int, bold: bool = False):
    key = (bold, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    paths = _BOLD_PATHS if bold else _REG_PATHS
    for p in paths:
        if os.path.exists(p):
            try:
                f = ImageFont.truetype(p, size)
                _FONT_CACHE[key] = f
                return f
            except Exception:
                continue
    f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


def _text_w(draw, text: str, font) -> int:
    try:
        box = draw.textbbox((0, 0), text, font=font)
        return int(box[2] - box[0])
    except Exception:
        return len(text) * 10


def _truncate(draw, text: str, font, max_w: int) -> str:
    raw = (text or "").strip()
    if not raw or _text_w(draw, raw, font) <= max_w:
        return raw
    # Binary search / guaranteed-terminating shrink on original string (never grows!)
    lo, hi = 1, len(raw)
    best = raw[:1] + "..."
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = raw[:mid].rstrip(" .,;:-") + "..."
        if _text_w(draw, cand, font) <= max_w:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _wrap(draw, text: str, font, max_w: int, max_lines: int = 2) -> list[str]:
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    cur = ""
    used = 0
    for w in words:
        cand = f"{cur} {w}".strip()
        if _text_w(draw, cand, font) <= max_w:
            cur = cand
            used += 1
        else:
            if cur:
                lines.append(cur)
            if len(lines) >= max_lines:
                cur = ""
                break
            cur = w
            used += 1
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if lines and (used < len(words) or _text_w(draw, lines[-1], font) > max_w):
        lines[-1] = _truncate(draw, lines[-1], font, max_w)
    return lines


def _fit_title(draw, text: str, max_w: int, start_size: int = 62, min_size: int = 38):
    t = (text or "").strip()
    for sz in range(start_size, min_size - 1, -4):
        f = _font(sz, bold=True)
        if _text_w(draw, t, f) <= max_w:
            return f, [t]
    f = _font(min_size, bold=True)
    return f, _wrap(draw, t, f, max_w, max_lines=2)


def _cached(key: str, builder) -> Optional[bytes]:
    if not HAS_PIL:
        return None
    now = time.time()
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < CACHE_TTL:
            _CACHE.move_to_end(key)
            return hit[1]
    data = builder()
    with _CACHE_LOCK:
        _CACHE[key] = (now, data)
        _CACHE.move_to_end(key)
        while len(_CACHE) > CACHE_MAX:
            _CACHE.popitem(last=False)
    return data


def _draw_base_canvas(badge_right: str = ""):
    img = Image.new("RGB", (W, H), (11, 17, 32))
    draw = ImageDraw.Draw(img)

    # Outer subtle frame + top indigo accent stripe
    draw.rounded_rectangle((32, 32, W - 32, H - 32), radius=24, fill=(17, 24, 39), outline=(38, 51, 82), width=2)
    draw.rounded_rectangle((32, 32, W - 32, 42), radius=6, fill=(79, 70, 229))

    # Top-left brand mark + Venture News wordmark
    bx, by = 72, 74
    draw.rounded_rectangle((bx, by, bx + 44, by + 44), radius=11, fill=(55, 65, 198))
    draw.line([(bx + 10, by + 30), (bx + 19, by + 21), (bx + 25, by + 26), (bx + 35, by + 14)], fill=(255, 255, 255), width=4)
    draw.ellipse((bx + 31, by + 10, bx + 39, by + 18), fill=(74, 222, 128))
    draw.text((bx + 58, by + 7), "VENTURE NEWS", font=_font(24, bold=True), fill=(241, 245, 249))

    # Top-right context pill
    if badge_right:
        bf = _font(18, bold=True)
        bt = badge_right.upper()
        bw = _text_w(draw, bt, bf) + 32
        rx = W - 72 - bw
        draw.rounded_rectangle((rx, by + 4, rx + bw, by + 40), radius=18, fill=(30, 41, 74), outline=(79, 70, 229), width=1)
        draw.text((rx + 16, by + 11), bt, font=bf, fill=(165, 180, 252))

    # Footer bar
    draw.line([(72, H - 96), (W - 72, H - 96)], fill=(31, 41, 55), width=2)
    draw.text((72, H - 76), "venturenews.fyi", font=_font(22, bold=True), fill=(129, 140, 248))
    draw.text((W - 72 - _text_w(draw, "Daily Global Startup Funding Radar", _font(20)), H - 75), "Daily Global Startup Funding Radar", font=_font(20), fill=(148, 163, 184))
    return img, draw


def _draw_stat_strip(draw, stats: list[tuple[str, str]], y: int = 415):
    if not stats:
        return
    n = min(len(stats), 3)
    gap = 20
    total_w = W - 144
    box_w = (total_w - gap * (n - 1)) // n
    for i, (k, v) in enumerate(stats[:n]):
        x0 = 72 + i * (box_w + gap)
        x1 = x0 + box_w
        draw.rounded_rectangle((x0, y, x1, y + 96), radius=14, fill=(24, 34, 56), outline=(44, 58, 92), width=1)
        draw.text((x0 + 22, y + 16), k.upper(), font=_font(15, bold=True), fill=(148, 163, 184))
        vf = _font(28, bold=True)
        val = _truncate(draw, v or "—", vf, box_w - 44)
        draw.text((x0 + 22, y + 44), val, font=vf, fill=(248, 250, 252))


def _to_png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_generic_card(cache_key: str, *, badge: str, title: str, highlight: str, subtitle: str, stats: list[tuple[str, str]]) -> Optional[bytes]:
    def _build() -> bytes:
        img, draw = _draw_base_canvas(badge)
        y = 152
        tf, tlines = _fit_title(draw, title, W - 144, start_size=60, min_size=40)
        for line in tlines:
            draw.text((72, y), line, font=tf, fill=(255, 255, 255))
            y += int(tf.size * 1.18)

        if highlight:
            y += 6
            hf = _font(40, bold=True)
            h_txt = _truncate(draw, highlight, hf, W - 144)
            draw.text((72, y), h_txt, font=hf, fill=(129, 140, 248))
            y += 56

        if subtitle:
            sf = _font(25)
            for line in _wrap(draw, subtitle, sf, W - 144, max_lines=2):
                draw.text((72, y), line, font=sf, fill=(203, 213, 225))
                y += 34

        _draw_stat_strip(draw, stats, y=418)
        return _to_png(img)

    return _cached(cache_key, _build)
