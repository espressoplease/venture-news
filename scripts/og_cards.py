#!/usr/bin/env python3
"""Bold light-mode 1200x630 PNG OpenGraph social card renderer for Venture News.

Rendered at 2x supersampling (2400x1260 -> 1200x630 LANCZOS) for razor-sharp
logos, curves, and typography on X, LinkedIn, Slack, and iMessage.
Uses O(log n) binary-search truncation (guaranteed terminating) + 20-min LRU cache.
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

S = 2  # 2x supersampling for crisp anti-aliasing
W, H = 1200 * S, 630 * S
OUT_W, OUT_H = 1200, 630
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
    px = size * S
    key = (bold, px)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    paths = _BOLD_PATHS if bold else _REG_PATHS
    for p in paths:
        if os.path.exists(p):
            try:
                f = ImageFont.truetype(p, px)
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
        return len(text) * 10 * S


def _truncate(draw, text: str, font, max_w: int) -> str:
    s = (text or "").strip()
    if not s or max_w <= 24 * S:
        return ""
    if _text_w(draw, s, font) <= max_w:
        return s
    ell = "..."
    lo, hi = 0, len(s)
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = s[:mid].rstrip() + ell
        if _text_w(draw, cand, font) <= max_w:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best or ell


def _wrap(draw, text: str, font, max_w: int, max_lines: int = 2) -> list[str]:
    words = (text or "").split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if _text_w(draw, cand, font) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
                if len(lines) >= max_lines:
                    lines[-1] = _truncate(draw, lines[-1] + " " + w, font, max_w)
                    return lines
            cur = w
    if cur and len(lines) < max_lines:
        lines.append(_truncate(draw, cur, font, max_w))
    return lines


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
    if data:
        with _CACHE_LOCK:
            _CACHE[key] = (now, data)
            _CACHE.move_to_end(key)
            while len(_CACHE) > CACHE_MAX:
                _CACHE.popitem(last=False)
    return data


def _to_png(img: "Image.Image") -> bytes:
    out = img.resize((OUT_W, OUT_H), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _draw_vn_logo(draw, x: int, y: int, size: int) -> None:
    """Draw Venture News indigo rounded-square logo with crisp trendline + green dot."""
    rx = int(size * 0.25)
    draw.rounded_rectangle((x, y, x + size, y + size), radius=rx, fill=(45, 59, 158))
    u = size / 24.0
    pts = [
        (x + int(5.5 * u), y + int(16.5 * u)),
        (x + int(10.0 * u), y + int(12.0 * u)),
        (x + int(13.0 * u), y + int(15.0 * u)),
        (x + int(18.5 * u), y + int(8.5 * u)),
    ]
    lw = max(4, int(2.35 * u))
    draw.line(pts, fill=(255, 255, 255), width=lw, joint="curve")
    # Smooth round caps on joints
    jr = lw // 2
    for px, py in pts:
        draw.ellipse((px - jr, py - jr, px + jr, py + jr), fill=(255, 255, 255))
    # Bright green terminal dot
    gx, gy = x + int(18.5 * u), y + int(8.5 * u)
    gr = max(4, int(2.3 * u))
    draw.ellipse((gx - gr, gy - gr, gx + gr, gy + gr), fill=(74, 222, 128))


def _light_frame(badge: str, *, is_hero: bool = False):
    """Create crisp warm-cream + pure-white light-mode editorial card."""
    cream = (246, 246, 239)
    white = (255, 255, 255)
    border = (224, 219, 206)
    brand = (45, 59, 158)
    pill_bg = (238, 242, 255)
    pill_border = (199, 210, 254)

    img = Image.new("RGB", (W, H), cream)
    draw = ImageDraw.Draw(img)

    # Pure white elevated card inside warm cream frame
    pad = 26 * S
    draw.rounded_rectangle((pad, pad, W - pad, H - pad), radius=26 * S, fill=white, outline=border, width=2 * S)
    # Bold top brand accent bar clipped nicely inside top
    draw.rounded_rectangle((pad, pad, W - pad, pad + 26 * S), radius=26 * S, fill=brand)
    draw.rectangle((pad, pad + 14 * S, W - pad, pad + 32 * S), fill=white)

    # Top-right badge pill
    if badge:
        bf = _font(19 if is_hero else 17, bold=True)
        btxt = _truncate(draw, badge.upper(), bf, 400 * S)
        bw = _text_w(draw, btxt, bf)
        bx1 = W - 64 * S
        bx0 = bx1 - bw - 36 * S
        by0 = (74 if is_hero else 66) * S
        by1 = by0 + (44 if is_hero else 38) * S
        draw.rounded_rectangle((bx0, by0, bx1, by1), radius=22 * S, fill=pill_bg, outline=pill_border, width=2 * S)
        draw.text((bx0 + 18 * S, by0 + (10 if is_hero else 8) * S), btxt, font=bf, fill=brand)

    # Footer separator & brand domain
    fy = H - 96 * S
    draw.line((64 * S, fy, W - 64 * S, fy), fill=(235, 231, 222), width=2 * S)
    draw.text((64 * S, fy + 16 * S), "venturenews.fyi", font=_font(26, bold=True), fill=brand)
    rf = _font(21, bold=False)
    rtxt = "Free · Updated daily · Global startup funding"
    rw = _text_w(draw, rtxt, rf)
    draw.text((W - 64 * S - rw, fy + 20 * S), rtxt, font=rf, fill=(104, 100, 90))

    return img, draw


def _draw_hero_card(
    cache_key: str,
    *,
    badge: str,
    explainer: str,
    stats: list[tuple[str, str]],
) -> Optional[bytes]:
    def _build() -> bytes:
        img, draw = _light_frame(badge or "Updated Daily", is_hero=True)
        ink = (20, 20, 19)
        brand = (45, 59, 158)

        # HUGE logo + HUGE wordmark
        _draw_vn_logo(draw, 64 * S, 68 * S, 114 * S)
        draw.text((202 * S, 80 * S), "Venture News", font=_font(82, bold=True), fill=ink)

        # Big bold 2-line explainer
        ef = _font(42, bold=True)
        lines = _wrap(draw, explainer, ef, W - 128 * S, max_lines=2)
        ey = 216 * S
        for ln in lines:
            draw.text((64 * S, ey), ln, font=ef, fill=(38, 42, 54))
            ey += 56 * S

        # 3 chunky high-contrast stat/feature tiles
        n = min(len(stats), 3)
        if n > 0:
            gap = 22 * S
            tile_w = (W - 128 * S - gap * (n - 1)) // n
            ty0 = 368 * S
            ty1 = 502 * S
            for i, (lbl, val) in enumerate(stats[:n]):
                x0 = 64 * S + i * (tile_w + gap)
                x1 = x0 + tile_w
                bg = (238, 242, 255) if i == 0 else (248, 247, 242)
                bd = (199, 210, 254) if i == 0 else (228, 223, 212)
                draw.rounded_rectangle((x0, ty0, x1, ty1), radius=18 * S, fill=bg, outline=bd, width=2 * S)
                draw.text((x0 + 24 * S, ty0 + 20 * S), _truncate(draw, lbl.upper(), _font(17, bold=True), tile_w - 48 * S), font=_font(17, bold=True), fill=(104, 100, 90))
                val_col = brand if i == 0 else ink
                vf = _font(40, bold=True)
                draw.text((x0 + 24 * S, ty0 + 54 * S), _truncate(draw, str(val), vf, tile_w - 48 * S), font=vf, fill=val_col)

        return _to_png(img)

    return _cached(cache_key, _build)


def render_generic_card(
    cache_key: str,
    *,
    badge: str,
    title: str,
    highlight: str,
    subtitle: str,
    stats: list[tuple[str, str]],
) -> Optional[bytes]:
    # Route homepage default card to the extra-bold Hero lockup
    if cache_key.startswith("vn:default:"):
        explainer = "Daily updates on startup funding rounds, founder essays, and VC podcasts."
        hero_stats = []
        if highlight:
            hero_stats.append(("Raised This Week", highlight.replace(" raised this week", "")))
        for k, v in stats:
            if len(hero_stats) < 3:
                hero_stats.append((k, v))
        return _draw_hero_card(cache_key, badge="Updated Daily", explainer=explainer, stats=hero_stats)

    def _build() -> bytes:
        img, draw = _light_frame(badge, is_hero=False)
        ink = (20, 20, 19)
        brand = (45, 59, 158)
        muted = (84, 80, 72)

        # Header brand lockup
        _draw_vn_logo(draw, 64 * S, 60 * S, 54 * S)
        draw.text((132 * S, 68 * S), "Venture News", font=_font(32, bold=True), fill=ink)

        # Big bold page title
        tf = _font(56 if len(title) <= 28 else 46, bold=True)
        t_lines = _wrap(draw, title, tf, W - 128 * S, max_lines=2)
        y = 140 * S
        for ln in t_lines:
            draw.text((64 * S, y), ln, font=tf, fill=ink)
            y += (64 if len(title) <= 28 else 54) * S

        if highlight:
            hf = _font(36, bold=True)
            draw.text((64 * S, y + 6 * S), _truncate(draw, highlight, hf, W - 128 * S), font=hf, fill=brand)
            y += 52 * S

        if subtitle:
            sf = _font(25, bold=False)
            for ln in _wrap(draw, subtitle, sf, W - 128 * S, max_lines=2):
                draw.text((64 * S, y + 8 * S), ln, font=sf, fill=muted)
                y += 34 * S

        # Chunky stat cards strip
        n = min(len(stats), 3)
        if n > 0:
            gap = 20 * S
            tile_w = (W - 128 * S - gap * (n - 1)) // n
            ty0 = 382 * S
            ty1 = 502 * S
            for i, (lbl, val) in enumerate(stats[:n]):
                x0 = 64 * S + i * (tile_w + gap)
                x1 = x0 + tile_w
                draw.rounded_rectangle((x0, ty0, x1, ty1), radius=16 * S, fill=(248, 247, 242), outline=(228, 223, 212), width=2 * S)
                draw.text((x0 + 22 * S, ty0 + 18 * S), _truncate(draw, lbl.upper(), _font(16, bold=True), tile_w - 44 * S), font=_font(16, bold=True), fill=(104, 100, 90))
                vf = _font(34, bold=True)
                draw.text((x0 + 22 * S, ty0 + 48 * S), _truncate(draw, str(val), vf, tile_w - 44 * S), font=vf, fill=ink)

        return _to_png(img)

    return _cached(cache_key, _build)
