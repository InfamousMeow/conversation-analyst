"""Render the 'amber' red panda skin: coloured PNGs in the owner's hand-drawn
design language (big round eyes, pointed ears with inner detail, oval nose,
slightly open mouth, paws-on-belly sitting, curled resting ball) in the rust /
cream / chocolate palette. Run from the repo root:

    python panda_skins/amber/generate.py
"""
from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw

SIZE = 400
FUR = (169, 86, 46)
FUR_DARK = (122, 63, 32)
CREAM = (246, 220, 200)
CHOC = (62, 39, 35)
BLUSH = (233, 150, 138)
WHITE = (255, 255, 255)
OUTLINE = CHOC


def _ear(d: ImageDraw.ImageDraw, cx: float, cy: float, direction: int, flop: float = 0.0) -> None:
    """Pointed ear with inner detail; flop tilts the tip sideways (error pose)."""
    tip = (cx + direction * (18 - flop * 34), cy - 58 + flop * 26)
    base_a = (cx - direction * 26, cy + 14)
    base_b = (cx + direction * 30, cy + 10)
    d.polygon([tip, base_a, base_b], fill=FUR, outline=OUTLINE, width=3)
    inner = [(tip[0] * 0.72 + p[0] * 0.28, tip[1] * 0.72 + p[1] * 0.28) for p in (tip, base_a, base_b)]
    d.polygon(inner, fill=CHOC)


def _eye(d: ImageDraw.ImageDraw, cx: float, cy: float, look=(0.0, 0.0), closed: bool = False) -> None:
    if closed:
        d.arc((cx - 18, cy - 10, cx + 18, cy + 14), start=200, end=340, fill=CHOC, width=4)
        return
    d.ellipse((cx - 20, cy - 20, cx + 20, cy + 20), fill=CHOC)
    gx, gy = cx - 7 + look[0] * 8, cy - 7 + look[1] * 8
    d.ellipse((gx, gy, gx + 11, gy + 11), fill=WHITE)
    d.ellipse((gx + 12, gy + 12, gx + 17, gy + 17), fill=WHITE)


def _face(d: ImageDraw.ImageDraw, hx: float, hy: float, r: float, eyes="open", look=(0, 0), mouth="smile", tilt=0.0) -> None:
    # cream face patch
    d.ellipse((hx - r * 0.62, hy - r * 0.25, hx + r * 0.62, hy + r * 0.78), fill=CREAM)
    _ear(d, hx - r * 0.72, hy - r * 0.62, -1, flop=tilt if tilt > 0 else 0.0)
    _ear(d, hx + r * 0.72, hy - r * 0.62, 1, flop=max(0.0, -tilt))
    ex = r * 0.38
    if eyes == "open":
        _eye(d, hx - ex, hy - r * 0.05, look)
        _eye(d, hx + ex, hy - r * 0.05, look)
    elif eyes == "happy":
        d.arc((hx - ex - 18, hy - 18, hx - ex + 18, hy + 14), start=180, end=340, fill=CHOC, width=4)
        d.arc((hx + ex - 18, hy - 18, hx + ex + 18, hy + 14), start=180, end=340, fill=CHOC, width=4)
    elif eyes == "closed":
        _eye(d, hx - ex, hy, closed=True)
        _eye(d, hx + ex, hy, closed=True)
    elif eyes == "flat":
        d.line((hx - ex - 16, hy - 2, hx - ex + 16, hy - 2), fill=CHOC, width=5)
        d.line((hx + ex - 16, hy - 2, hx + ex + 16, hy - 2), fill=CHOC, width=5)
    # nose + mouth
    d.ellipse((hx - 10, hy + r * 0.30, hx + 10, hy + r * 0.30 + 14), fill=CHOC)
    if mouth == "smile":
        d.arc((hx - 16, hy + r * 0.30, hx + 16, hy + r * 0.30 + 26), start=10, end=170, fill=CHOC, width=4)
    elif mouth == "open":
        d.ellipse((hx - 12, hy + r * 0.32, hx + 12, hy + r * 0.32 + 22), fill=CHOC)
    elif mouth == "flat":
        d.line((hx - 14, hy + r * 0.30 + 18, hx + 14, hy + r * 0.30 + 18), fill=CHOC, width=4)
    # blush
    for side in (-1, 1):
        d.ellipse((hx + side * r * 0.66 - 14, hy + r * 0.28, hx + side * r * 0.66 + 14, hy + r * 0.28 + 18), fill=BLUSH)


def _tail(d: ImageDraw.ImageDraw, path, radius: float = 34) -> None:
    """Striped tail: alternating circles along a path of (x, y) points."""
    for i, (x, y) in enumerate(path):
        colour = FUR if i % 2 == 0 else FUR_DARK
        r = radius * (1.0 if i < len(path) - 2 else 0.85)
        d = _tail.draw  # type: ignore[attr-defined]
        d.ellipse((x - r, y - r, x + r, y + r), fill=colour, outline=OUTLINE, width=3)


def _tail_bind(d: ImageDraw.ImageDraw) -> None:
    _tail.draw = d  # type: ignore[attr-defined]


def _body(d: ImageDraw.ImageDraw, bx: float, by: float, rx: float, ry: float) -> None:
    d.ellipse((bx - rx, by - ry, bx + rx, by + ry), fill=FUR, outline=OUTLINE, width=3)
    d.ellipse((bx - rx * 0.55, by - ry * 0.35, bx + rx * 0.55, by + ry * 0.85), fill=CREAM)


def _paw(d: ImageDraw.ImageDraw, cx: float, cy: float, rx: float = 24, ry: float = 16) -> None:
    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=CHOC, outline=OUTLINE, width=3)


def render(pose: str) -> Image.Image:
    im = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    _tail_bind(d)

    if pose == "resting":
        # curled ball, tail wrapped around the bottom, sleeping face (her RESTING)
        d.ellipse((70, 90, 330, 330), fill=FUR, outline=OUTLINE, width=3)
        path = [(95, 300), (140, 322), (200, 330), (260, 322), (305, 300)]
        for i, (x, y) in enumerate(path):
            r = 30 if i in (0, len(path) - 1) else 34
            colour = FUR_DARK if i % 2 else FUR
            d.ellipse((x - r, y - r, x + r, y + r), fill=colour, outline=OUTLINE, width=3)
        # round rim ears + sleeping face on the upper part of the ball
        d.ellipse((118, 96, 168, 146), fill=FUR_DARK, outline=OUTLINE, width=3)
        d.ellipse((232, 96, 282, 146), fill=FUR_DARK, outline=OUTLINE, width=3)
        d.ellipse((132, 128, 268, 240), fill=CREAM)
        _eye(d, 168, 172, closed=True)
        _eye(d, 232, 172, closed=True)
        d.ellipse((190, 196, 210, 210), fill=CHOC)
        d.arc((186, 212, 214, 228), start=10, end=170, fill=CHOC, width=3)
        d.ellipse((128, 190, 156, 208), fill=BLUSH)
        d.ellipse((244, 190, 272, 208), fill=BLUSH)
        return im

    hx, hy, r = 200, 150, 95
    if pose == "working":
        hx, hy = 200, 168  # hunched: head lower over the body
        _tail(d, [(318, 250), (330, 290), (316, 330), (276, 344)])
        _body(d, 200, 300, 92, 62)
        _face(d, hx, hy, r, eyes="closed", mouth="smile")
        d.line((110, 352, 290, 352), fill=CHOC, width=4)  # desk edge
        _paw(d, 168, 340, 26, 14)
        _paw(d, 232, 340, 26, 14)
    elif pose == "thinking":
        _tail(d, [(322, 240), (336, 282), (318, 322), (278, 338)])
        _body(d, 200, 298, 88, 66)
        _face(d, hx, hy + 4, r, eyes="open", look=(0.7, -0.7), mouth="flat", tilt=0.35)
        _paw(d, 236, 236, 22, 16)  # paw to chin
        for i, (x, y, rr) in enumerate(((306, 96, 8), (326, 72, 11), (352, 42, 15))):
            d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=BLUSH)
    elif pose == "error":
        _tail(d, [(322, 240), (336, 282), (318, 322), (278, 338)])
        _body(d, 200, 298, 88, 66)
        _face(d, hx, hy + 4, r, eyes="flat", mouth="flat", tilt=-0.8)
    elif pose == "happy":
        _tail(d, [(322, 240), (336, 282), (318, 322), (278, 338)])
        _body(d, 200, 298, 88, 66)
        _face(d, hx, hy, r, eyes="happy", mouth="open")
        _paw(d, 292, 120, 26, 20)  # paw raised high
        d.line((258, 150, 286, 132), fill=FUR, width=10)
    elif pose == "reading":
        _tail(d, [(322, 240), (336, 282), (318, 322), (278, 338)])
        _body(d, 200, 300, 88, 64)
        _face(d, 200, 178, r, eyes="closed", mouth="smile")
        _paw(d, 164, 336, 24, 14)
        _paw(d, 236, 336, 24, 14)
        d.rectangle((156, 318, 244, 356), fill=CREAM, outline=OUTLINE, width=3)
        d.line((168, 330, 232, 330), fill=CHOC, width=3)
        d.line((168, 342, 220, 342), fill=CHOC, width=3)
    elif pose == "connecting":
        _tail(d, [(322, 240), (336, 282), (318, 322), (278, 338)])
        _body(d, 200, 298, 88, 66)
        _face(d, hx, hy, r, eyes="open", mouth="smile")
        _paw(d, 160, 236, 22, 16)
        _paw(d, 240, 236, 22, 16)
        d.arc((70, 120, 110, 160), start=200, end=340, fill=BLUSH, width=4)
        d.arc((64, 170, 96, 200), start=200, end=340, fill=BLUSH, width=4)
    else:  # idle / listening: sitting, paws tucked on the belly
        _tail(d, [(95, 300), (140, 322), (200, 330), (260, 322), (305, 300)])
        _body(d, 200, 296, 88, 68)
        _face(d, hx, hy, r, eyes="open", mouth="smile")
        _paw(d, 164, 250, 22, 16)
        _paw(d, 236, 250, 22, 16)
    return im


POSES = {
    "connecting": "resting",  # curled ball while connecting (design rule)
    "idle": "idle",
    "listening": "idle",
    "thinking": "thinking",
    "working": "working",
    "error": "error",
    "happy": "happy",
    "reading": "reading",
    "resting": "resting",
}


def main() -> None:
    out = os.path.dirname(os.path.abspath(__file__))
    for name in POSES:
        render(POSES[name]).save(os.path.join(out, f"panda_{name}.png"))
    # preview sheet: 3 columns
    names = ["idle", "listening", "thinking", "working", "reading", "happy", "error", "resting"]
    cell = 200
    sheet = Image.new("RGBA", (cell * 4, cell * 2), (255, 252, 246, 255))
    for i, name in enumerate(names):
        art = render(POSES[name]).resize((cell - 10, cell - 10))
        sheet.paste(art, ((i % 4) * cell + 5, (i // 4) * cell + 5), art)
    sheet.save(os.path.join(out, "preview.png"))
    print("amber skin rendered:", ", ".join(sorted(POSES)))


if __name__ == "__main__":
    main()
