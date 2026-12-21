"""Deskclip -- the paperclip's look (SPEC 5.2). One drawing implementation, shared by the main pet window
(deskclip.py) and every swarm member in Nuclear mode (nuclear.py, SPEC 9), so there is never a second one to
keep in sync or let drift. Pure drawing onto a caller-supplied tkinter.Canvas: this module owns no window,
no state, and no animation timer of its own -- the caller drives `anim_t`/`talking`/`wave_elapsed` every
frame and this just paints what that says to paint.
"""
from __future__ import annotations

import math
import tkinter as tk

CHAR_W, CHAR_H = 90, 130       # the character's own area
BUBBLE_W, BUBBLE_H = 240, 90   # reserved above it; blank (no bubble drawn) when text is None
WINDOW_W = max(CHAR_W, BUBBLE_W)   # a window must be at least this wide or the bubble gets clipped (found
WINDOW_H = BUBBLE_H + CHAR_H       # the hard way once already -- see README "Where I left off")

BG = "#f4f4f4"
WIRE = "#5a6b8c"
EYE = "#20242e"
BUBBLE_FILL = "#fffef0"
BUBBLE_OUTLINE = "#20242e"


def draw(canvas: tk.Canvas, anim_t: int, talking: bool, wave_elapsed: float | None = None,
         text: str | None = None) -> None:
    """Clear and redraw `canvas` (expected to be WINDOW_W x WINDOW_H): the character always, plus the speech
    bubble when `text` is not None. `wave_elapsed` is seconds since a "wave"-mood response started showing
    (draws one swing of the arm while < 0.8s), or None for no wave arm this frame."""
    canvas.delete("all")
    cx = WINDOW_W / 2
    top = BUBBLE_H + 14
    bob = math.sin(anim_t / 6.0) * 2.0
    cy = top + bob

    # outer loop: a tall thin "stadium" outline (two verticals + two semicircle caps)
    loop_w, loop_h = 34, 92
    x0, x1 = cx - loop_w / 2, cx + loop_w / 2
    y0, y1 = cy, cy + loop_h
    r = loop_w / 2
    canvas.create_line(x0, y0 + r, x0, y1 - r, width=5, fill=WIRE, capstyle=tk.ROUND)
    canvas.create_line(x1, y0 + r, x1, y1 - r, width=5, fill=WIRE, capstyle=tk.ROUND)
    canvas.create_arc(x0, y0, x1, y0 + 2 * r, start=0, extent=180, style=tk.ARC, width=5, outline=WIRE)
    canvas.create_arc(x0, y1 - 2 * r, x1, y1, start=180, extent=180, style=tk.ARC, width=5, outline=WIRE)

    # inner loop: a shorter capsule, inset and open at the bottom -- the classic interlocking look
    iw, ih = loop_w - 14, loop_h - 24
    ix0, ix1 = cx - iw / 2, cx + iw / 2
    iy0 = y0 + 10
    ir = iw / 2
    canvas.create_line(ix0, iy0 + ir, ix0, iy0 + ih, width=4, fill=WIRE, capstyle=tk.ROUND)
    canvas.create_line(ix1, iy0 + ir, ix1, iy0 + ih, width=4, fill=WIRE, capstyle=tk.ROUND)
    canvas.create_arc(ix0, iy0, ix1, iy0 + 2 * ir, start=0, extent=180, style=tk.ARC, width=4, outline=WIRE)

    # face: two eyes and a mouth that flaps while a response is showing ("talking")
    eye_y = cy + 22
    canvas.create_oval(cx - 10, eye_y - 3, cx - 4, eye_y + 3, fill=EYE, outline="")
    canvas.create_oval(cx + 4, eye_y - 3, cx + 10, eye_y + 3, fill=EYE, outline="")
    mouth_open = talking and (anim_t % 4 < 2)
    if mouth_open:
        canvas.create_oval(cx - 5, eye_y + 10, cx + 5, eye_y + 16, outline=EYE, width=2)
    else:
        canvas.create_line(cx - 5, eye_y + 13, cx + 5, eye_y + 13, width=2, fill=EYE, capstyle=tk.ROUND)

    # a wave arm: one swing out-and-back, only right after a "wave"-mood response starts
    if wave_elapsed is not None and wave_elapsed < 0.8:
        angle = math.sin(wave_elapsed / 0.8 * math.pi) * 40
        ax, ay = x1, cy + 20
        bx = ax + 18 * math.cos(math.radians(-30 - angle))
        by = ay + 18 * math.sin(math.radians(-30 - angle))
        canvas.create_line(ax, ay, bx, by, width=4, fill=WIRE, capstyle=tk.ROUND)

    if text is not None:
        bx0, by0 = (WINDOW_W - BUBBLE_W) / 2, 4
        bx1, by1 = bx0 + BUBBLE_W, by0 + BUBBLE_H - 14
        canvas.create_rectangle(bx0, by0, bx1, by1, fill=BUBBLE_FILL, outline=BUBBLE_OUTLINE, width=2)
        canvas.create_polygon(cx - 8, by1, cx + 8, by1, cx, by1 + 12, fill=BUBBLE_FILL, outline=BUBBLE_OUTLINE)
        canvas.create_text((bx0 + bx1) / 2, (by0 + by1) / 2, text=text, width=BUBBLE_W - 16,
                           font=("Segoe UI", 9), fill=EYE, justify="center")
