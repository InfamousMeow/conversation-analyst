"""Render the 'amber' red panda skin: coloured PNGs in the owner's hand-drawn
design language. The 2026-12-04 revision follows her written spec:

- face: big round eyes with big round pupils, white round eyebrow circles,
  round glasses, swirly spiral blush on the cheeks, small :3-style smile,
  white pointed ears
- resting: curled ball, head resting on its tail, no glasses, closed eyes
- working: glasses, eyes looking DOWN at a stack of books/papers with sticky
  notes sticking out, held in both paws, tongue out in concentration
- listening/idle: pupils straight at the viewer, :3 smile, tail curled around
  the lower half, one small foot sticking out
- success/happy: XD eyes (sideways X), open mouth with little teeth, paw up
- thinking: pupils up-left, paw on the chin

Run from the repo root:  python panda_skins/amber/generate.py
"""
from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw

SIZE = 400
FUR = (169, 86, 46)
FUR_DARK = (122, 63, 32)
CREAM = (246, 220, 200)
WHITE = (255, 255, 255)
CHOC = (62, 39, 35)
BLUSH = (233, 130, 130)
BLUSH_DEEP = (198, 100, 96)
TONGUE = (226, 132, 128)
OUTLINE = CHOC
S = 0.82  # overall scale: the panda stays comfortably inside the frame

HEAD_R = 78 * S
HEAD_Y = 168 * S
BODY_RX, BODY_RY = 74 * S, 58 * S
BODY_Y = 268 * S
EYE_DX = 30 * S
EYE_R = 15 * S
PUPIL_R = 8 * S


def _ear(d: ImageDraw.ImageDraw, cx: float, cy: float, direction: int, flop: float = 0.0) -> None:
    """White pointed ear with chocolate inner detail; flop folds one down."""
    tip = (cx + direction * (14 - flop * 40), cy - 46 * S + flop * 30)
    base_a = (cx - direction * 22 * S, cy + 12 * S)
    base_b = (cx + direction * 26 * S, cy + 8 * S)
    d.polygon([tip, base_a, base_b], fill=WHITE, outline=OUTLINE, width=3)
    inner = [(tip[0] * 0.7 + p[0] * 0.3, tip[1] * 0.7 + p[1] * 0.3) for p in (tip, base_a, base_b)]
    d.polygon(inner, fill=CHOC)


def _spiral(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, colour=BLUSH_DEEP) -> None:
    """Swirly blush: a true archimedean spiral polyline so the swirl reads even
    at sprite size (concentric arcs aliased into a plain oval at small radii)."""
    pts = []
    for i in range(61):
        t = i / 60.0
        ang = math.pi * 2 * 1.6 * t + math.pi * 0.75
        rad = r * (1.0 - 0.82 * t)
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    d.line(pts, fill=colour, width=2, joint="curve")


def _glasses(d: ImageDraw.ImageDraw, hx: float, hy: float, look=(0.0, 0.0),
             lenses="round", pupils="round") -> None:
    """Round glasses with a bridge + temple arms; eyes live inside the lenses."""
    lens_r = 20 * S
    lx, rx, ey = hx - EYE_DX, hx + EYE_DX, hy
    for cx in (lx, rx):
        if lenses == "round":
            d.ellipse((cx - lens_r, ey - lens_r, cx + lens_r, ey + lens_r),
                      outline=OUTLINE, width=4)
        else:  # rectangular
            d.rounded_rectangle((cx - lens_r, ey - lens_r * 0.8, cx + lens_r, ey + lens_r * 0.8),
                                radius=6, outline=OUTLINE, width=4)
    d.line((lx + lens_r, ey, rx - lens_r, ey), fill=OUTLINE, width=4)
    d.line((lx - lens_r, ey - 2, hx - HEAD_R * 0.72, ey - 10), fill=OUTLINE, width=3)
    d.line((rx + lens_r, ey - 2, hx + HEAD_R * 0.72, ey - 10), fill=OUTLINE, width=3)
    for cx in (lx, rx):
        if pupils == "round":
            px, py = cx + look[0] * 6, ey + look[1] * 6
            d.ellipse((px - PUPIL_R, py - PUPIL_R, px + PUPIL_R, py + PUPIL_R), fill=CHOC)
            d.ellipse((px - 3 + PUPIL_R * 0.4, py - 4, px + 2 + PUPIL_R * 0.4, py + 1), fill=WHITE)
        elif pupils == "down":
            px, py = cx + look[0] * 6, ey + 6
            d.ellipse((px - PUPIL_R, py - PUPIL_R * 0.7, px + PUPIL_R, py + PUPIL_R * 1.1), fill=CHOC)
            d.ellipse((px - 3, py - 3, px + 2, py + 2), fill=WHITE)
        elif pupils == "x":  # XD: sideways X
            d.line((cx - 10, ey - 10, cx + 10, ey + 10), fill=CHOC, width=5)
            d.line((cx - 10, ey + 10, cx + 10, ey - 10), fill=CHOC, width=5)
        elif pupils == "closed":
            d.arc((cx - 12, ey - 8, cx + 12, ey + 12), start=190, end=350, fill=CHOC, width=4)
        elif pupils == "flat":
            d.line((cx - 10, ey - 2, cx + 10, ey - 2), fill=CHOC, width=4)


def _brows(d: ImageDraw.ImageDraw, hx: float, hy: float) -> None:
    """White round eyebrow circles above the glasses (size matched to the eyes,
    close enough to sit visibly between the glasses tops and the hairline)."""
    r = 9 * S
    for cx in (hx - EYE_DX, hx + EYE_DX):
        d.ellipse((cx - r, hy - 34 * S - r, cx + r, hy - 34 * S + r), fill=WHITE, outline=OUTLINE, width=2)


def _nose_mouth(d: ImageDraw.ImageDraw, hx: float, hy: float, mouth: str = "smile") -> None:
    d.ellipse((hx - 9, hy + 20 * S, hx + 9, hy + 20 * S + 13), fill=CHOC)
    my = hy + 20 * S + 13
    if mouth == ":3":
        d.arc((hx - 16, my - 2, hx - 1, my + 16), start=20, end=170, fill=CHOC, width=4)
        d.arc((hx + 1, my - 2, hx + 16, my + 16), start=10, end=160, fill=CHOC, width=4)
    elif mouth == "open":
        d.ellipse((hx - 13, my - 2, hx + 13, my + 22), fill=CHOC)
        d.polygon([(hx - 8, my - 2), (hx - 3, my + 5), (hx + 2, my - 2)], fill=WHITE)   # lil teeth
        d.polygon([(hx + 2, my - 2), (hx + 8, my - 2), (hx + 5, my + 5)], fill=WHITE)
    elif mouth == "flat":
        d.line((hx - 12, my + 6, hx + 12, my + 6), fill=CHOC, width=4)
    elif mouth == "tongue":
        d.arc((hx - 16, my - 2, hx + 16, my + 14), start=20, end=160, fill=CHOC, width=4)
        d.ellipse((hx - 5, my + 6, hx + 9, my + 26), fill=TONGUE, outline=CHOC, width=2)
    else:  # small smile
        d.arc((hx - 14, my - 2, hx + 14, my + 14), start=20, end=160, fill=CHOC, width=4)


def _face(d: ImageDraw.ImageDraw, hx: float, hy: float, *, glasses: bool = True,
          pupils: str = "round", look=(0.0, 0.0), mouth: str = "smile",
          tilt: float = 0.0, brows: bool = True) -> None:
    # ears first (behind the head), white with chocolate inner
    _ear(d, hx - HEAD_R * 0.74, hy - HEAD_R * 0.55, -1, flop=tilt if tilt > 0 else 0.0)
    _ear(d, hx + HEAD_R * 0.74, hy - HEAD_R * 0.55, 1, flop=max(0.0, -tilt))
    d.ellipse((hx - HEAD_R, hy - HEAD_R, hx + HEAD_R, hy + HEAD_R), fill=FUR, outline=OUTLINE, width=3)
    d.ellipse((hx - HEAD_R * 0.62, hy - HEAD_R * 0.18, hx + HEAD_R * 0.62, hy + HEAD_R * 0.86), fill=CREAM)
    if brows:
        _brows(d, hx, hy)
    if glasses:
        _glasses(d, hx, hy, look=look, pupils=pupils)
    elif pupils == "round":
        for cx in (hx - EYE_DX, hx + EYE_DX):
            d.ellipse((cx - EYE_R, hy - EYE_R, cx + EYE_R, hy + EYE_R), fill=CHOC)
            d.ellipse((cx - 4 + look[0] * 5, hy - 5 + look[1] * 5, cx + 5 + look[0] * 5, hy + 4 + look[1] * 5), fill=WHITE)
    elif pupils == "closed":
        for cx in (hx - EYE_DX, hx + EYE_DX):
            d.arc((cx - 12, hy - 8, cx + 12, hy + 12), start=190, end=350, fill=CHOC, width=4)
    _nose_mouth(d, hx, hy, mouth)
    for side in (-1, 1):
        _spiral(d, hx + side * HEAD_R * 0.72, hy + 22 * S, 11 * S)


def _tail(d: ImageDraw.ImageDraw, path, radius: float = 27 * S) -> None:
    for i, (x, y) in enumerate(path):
        r = radius * (1.0 if i < len(path) - 2 else 0.85)
        colour = FUR if i % 2 == 0 else FUR_DARK
        d.ellipse((x - r, y - r, x + r, y + r), fill=colour, outline=OUTLINE, width=3)


def _body(d: ImageDraw.ImageDraw, bx: float, by: float) -> None:
    d.ellipse((bx - BODY_RX, by - BODY_RY, bx + BODY_RX, by + BODY_RY), fill=FUR, outline=OUTLINE, width=3)
    d.ellipse((bx - BODY_RX * 0.55, by - BODY_RY * 0.3, bx + BODY_RX * 0.55, by + BODY_RY * 0.85), fill=CREAM)


def _paw(d: ImageDraw.ImageDraw, cx: float, cy: float, rx: float = 20 * S, ry: float = 14 * S) -> None:
    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=CHOC, outline=OUTLINE, width=3)


def _book_stack(d: ImageDraw.ImageDraw, cx: float, cy: float) -> None:
    """Stacked books/papers with sticky notes sticking out, held in both paws."""
    widths = (96 * S, 84 * S, 72 * S)
    h = 16 * S
    y = cy
    for i, w in enumerate(widths):
        colour = (CREAM, WHITE, CREAM)[i]
        d.rectangle((cx - w / 2, y, cx + w / 2, y + h), fill=colour, outline=OUTLINE, width=3)
        # sticky note sticking out of the page block
        d.rectangle((cx + w / 2 - 10, y - 8, cx + w / 2 + 10, y + 6),
                    fill=(BLUSH, WHITE, BLUSH)[i], outline=OUTLINE, width=2)
        y += h + 2
    _paw(d, cx - widths[0] / 2 - 10, cy + h, 18 * S, 13 * S)
    _paw(d, cx + widths[0] / 2 + 10, cy + h, 18 * S, 13 * S)


def render(pose: str) -> Image.Image:
    im = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    if pose == "resting":
        # curled ball, head resting ON its tail, no glasses, closed eyes
        cx, cy, r = 200 * S + 40, 240 * S + 30, 92 * S
        # tail curled up so its striped tip sits under the cheek
        tail_path = [(cx - r + 6, cy + 40), (cx - r * 0.4, cy + r * 0.86), (cx + r * 0.2, cy + r * 0.95),
                     (cx + r * 0.8, cy + r * 0.72), (cx + r * 0.98, cy + r * 0.2),
                     (cx + r * 0.8, cy - r * 0.45), (cx + r * 0.3, cy - r * 0.75)]
        _tail(d, tail_path, radius=24 * S)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=FUR, outline=OUTLINE, width=3)
        d.ellipse((cx - r * 0.62, cy - r * 0.45, cx + r * 0.62, cy + r * 0.6), fill=CREAM)
        _ear(d, cx - r * 0.5, cy - r * 0.72, -1)
        _ear(d, cx + r * 0.5, cy - r * 0.72, 1)
        for cxE in (cx - 30 * S, cx + 30 * S):
            d.arc((cxE - 12, cy - 26, cxE + 12, cy), start=190, end=350, fill=CHOC, width=4)
        d.ellipse((cx - 9, cy - 8, cx + 9, cy + 5), fill=CHOC)
        d.arc((cx - 14, cy + 4, cx + 14, cy + 20), start=20, end=160, fill=CHOC, width=4)
        for side in (-1, 1):
            _spiral(d, cx + side * r * 0.58, cy + 6, 10 * S)
        return im

    if pose == "working":
        # hunched over the books, glasses, pupils down, tongue out
        _tail(d, [(300 * S + 60, 226 * S + 40), (312 * S + 60, 264 * S + 40), (296 * S + 60, 300 * S + 40), (260 * S + 60, 314 * S + 40)])
        _body(d, 200 * S + 40, BODY_Y + 14)
        d.line((96 * S + 40, 330 * S + 30, 304 * S + 40, 330 * S + 30), fill=CHOC, width=4)  # desk edge
        _face(d, 200 * S + 40, HEAD_Y + 18, pupils="down", look=(0.0, 0.0), mouth="tongue")
        _book_stack(d, 200 * S + 40, 272 * S + 30)
        return im

    if pose == "thinking":
        _tail(d, [(300 * S + 60, 226 * S + 40), (312 * S + 60, 264 * S + 40), (296 * S + 60, 300 * S + 40), (260 * S + 60, 314 * S + 40)])
        _body(d, 200 * S + 40, BODY_Y)
        _face(d, 200 * S + 40, HEAD_Y, pupils="round", look=(-0.8, -0.9), mouth="flat", tilt=0.3)
        _paw(d, 226 * S + 40, 216 * S + 40, 18 * S, 14 * S)  # paw on the chin
        return im

    if pose == "happy":
        _tail(d, [(300 * S + 60, 226 * S + 40), (312 * S + 60, 264 * S + 40), (296 * S + 60, 300 * S + 40), (260 * S + 60, 314 * S + 40)])
        _body(d, 200 * S + 40, BODY_Y)
        _face(d, 200 * S + 40, HEAD_Y, pupils="x", mouth="open")
        _paw(d, 272 * S + 40, 116 * S + 40, 22 * S, 17 * S)  # paw up for success
        d.line((244 * S + 40, 148 * S + 40, 264 * S + 40, 130 * S + 40), fill=FUR, width=10)
        return im

    if pose == "error":
        _tail(d, [(300 * S + 60, 226 * S + 40), (312 * S + 60, 264 * S + 40), (296 * S + 60, 300 * S + 40), (260 * S + 60, 314 * S + 40)])
        _body(d, 200 * S + 40, BODY_Y)
        _face(d, 200 * S + 40, HEAD_Y, pupils="flat", mouth="flat", tilt=-0.85)
        return im

    if pose == "reading":
        _tail(d, [(300 * S + 60, 226 * S + 40), (312 * S + 60, 264 * S + 40), (296 * S + 60, 300 * S + 40), (260 * S + 60, 314 * S + 40)])
        _body(d, 200 * S + 40, BODY_Y + 8)
        _face(d, 200 * S + 40, HEAD_Y + 10, pupils="down", mouth="smile")
        # one open paper in both paws
        d.rectangle((128 * S + 40, 282 * S + 30, 272 * S + 40, 318 * S + 30), fill=CREAM, outline=OUTLINE, width=3)
        d.line((200 * S + 40, 282 * S + 30, 200 * S + 40, 318 * S + 30), fill=CHOC, width=3)
        _paw(d, 138 * S + 40, 288 * S + 30, 16 * S, 12 * S)
        _paw(d, 262 * S + 40, 288 * S + 30, 16 * S, 12 * S)
        return im

    # idle / listening / connecting-default: sitting, tail curled around lower half,
    # one small foot sticking out, :3 smile, pupils straight at the viewer
    _tail(d, [(116 * S + 40, 306 * S + 20), (150 * S + 40, 326 * S + 20),
              (200 * S + 40, 332 * S + 20), (250 * S + 40, 326 * S + 20),
              (284 * S + 40, 306 * S + 20)])
    _body(d, 200 * S + 40, BODY_Y)
    _face(d, 200 * S + 40, HEAD_Y, pupils="round", look=(0.0, 0.0), mouth=":3")
    _paw(d, 160 * S + 40, 240 * S + 30, 18 * S, 13 * S)
    _paw(d, 240 * S + 40, 240 * S + 30, 18 * S, 13 * S)
    # small foot sticking out from under the tail curl
    d.ellipse((258 * S + 40, 306 * S + 6, 292 * S + 40, 322 * S + 20), fill=CHOC, outline=OUTLINE, width=3)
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
    cell = 200
    sheet = Image.new("RGBA", (cell * 4, cell * 2), (255, 252, 246, 255))
    shown = ["idle", "thinking", "working", "reading", "happy", "error", "resting", "idle"]
    for i, name in enumerate(shown):
        art = render(POSES[name]).resize((cell - 10, cell - 10))
        sheet.paste(art, ((i % 4) * cell + 5, (i // 4) * cell + 5), art)
    sheet.save(os.path.join(out, "preview.png"))
    print("amber skin rendered:", ", ".join(sorted(POSES)))


if __name__ == "__main__":
    main()
