"""Progress bar of VOXA. The same file is used in TEXA and PIXA: change both copies."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont

GRADIENT = ("#2F6BEB", "#8B5CF6")   # colours of the VOXA logo


def _mix(a: tuple, b: tuple, t: float) -> tuple:
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _rgb(hexcol: str) -> tuple:
    return tuple(int(hexcol[i:i + 2], 16) for i in (1, 3, 5))


class ProgressBar(tk.Canvas):
    """Rounded progress bar in the colours of the VOXA logo that glides to its new value.
    Drawn pixel by pixel because Tk cannot draw smooth curves or gradients itself."""
    GAP = 3             # space between outline and filling
    STEPS = 320         # colour steps of the gradient

    def __init__(self, parent, font):
        self.h = tkfont.nametofont(font, root=parent).metrics("linespace") + 8
        super().__init__(parent, height=self.h, width=50, highlightthickness=0, borderwidth=0)
        self.w, self.value, self.target, self.end = 0, 0.0, 0.0, 0
        self.img = self.job = self.colors = None
        self.columns: dict = {}
        self.pic = self.create_image(0, 0, anchor="nw")
        self.label = self.create_text(0, self.h / 2, font=font)
        self.bind("<Configure>", self._resized)

    def destroy(self):
        if self.job:
            self.after_cancel(self.job)
        super().destroy()

    def recolor(self, c: dict):
        self.configure(background=c["bg"])
        self.colors = {"bg": _rgb(c["bg"]), "track": _rgb(c["bg2"]), "muted": c["muted"],
                       "grad": tuple(map(_rgb, GRADIENT))}
        self._redraw()

    def set(self, value: float):
        """value: 0 … 1. Forwards it glides, backwards (new job) it jumps."""
        self.target = max(0.0, min(1.0, value))
        if self.target < self.value:
            self.value = self.target
            self._show()
        elif self.target > self.value and not self.job:
            self._glide()

    def _glide(self):
        rest = self.target - self.value
        self.value = self.target if rest < 0.002 else self.value + max(0.002, rest * 0.15)
        self._show()
        self.job = self.after(16, self._glide) if self.value < self.target else None

    def _resized(self, e):
        if e.width != self.w:
            self.w = e.width
            self._redraw()

    def _redraw(self):
        self.columns.clear()
        if self.colors and self.w > 4 * self.h:
            self.img = tk.PhotoImage(master=self, width=self.w, height=self.h)
            self.itemconfigure(self.pic, image=self.img)
            self.end = self._end()
            self._paint(0, self.w)
            self._place_label()

    def _end(self) -> int:
        """Right edge of the filling in pixels (0 = empty)."""
        full = self.w - 2 * self.GAP
        return self.GAP + max(self.h - 2 * self.GAP, round(full * self.value)) if self.value > 0 else 0

    def _show(self):
        if self.img is None:
            return
        old, self.end = self.end, self._end()
        if old != self.end:                 # only the part that changed
            self._paint(max(0, min(old, self.end) - self.h), min(self.w, max(old, self.end) + 1))
        self._place_label()

    def _place_label(self):
        text = f"{round(self.value * 100)} %" if self.value > 0 else ""
        inside = self.end > 3 * self.h
        self.itemconfigure(self.label, text=text, anchor="e" if inside else "w",
                           fill="#FFFFFF" if inside else self.colors["muted"])
        self.coords(self.label, self.end - 11 if inside else self.end + 8, self.h / 2)

    def _column(self, step: int, out: float, fill: float | None) -> list[str]:
        """Colours of one pixel column. out/fill: horizontal distance to the straight part of outline/filling."""
        key = (step, out, fill)
        if key not in self.columns:
            c, mid, col = self.colors, self.h / 2, []
            grad = _mix(*c["grad"], step / self.STEPS)
            line = _mix(c["track"], grad, 0.7)

            def cover(radius, dx, dy):
                return max(0.0, min(1.0, radius - math.hypot(dx, dy) + 0.5))
            for y in range(self.h):
                dy = y + 0.5 - mid
                px = _mix(c["bg"], line, cover(mid, out, dy))
                px = _mix(px, c["track"], cover(mid - 1.2, out, dy))
                if fill is not None:
                    px = _mix(px, grad, cover(mid - self.GAP, fill, dy))
                col.append("#%02x%02x%02x" % tuple(round(v) for v in px))
            self.columns[key] = col
        return self.columns[key]

    def _paint(self, x0: int, x1: int):
        mid, cols = self.h / 2, []
        for x in range(x0, x1):
            px = x + 0.5
            fill = px - max(mid, min(px, self.end - mid + self.GAP)) if self.end and px < self.end + 1 else None
            cols.append(self._column(x * self.STEPS // self.w, px - max(mid, min(px, self.w - mid)), fill))
        if cols:
            self.img.put(" ".join("{" + " ".join(row) + "}" for row in zip(*cols)), to=(x0, 0))
