"""Wheel and trackpad scrolling for a canvas list that follows the fingers exactly (the maths, with no
window: `scroll_offset.py`). One place for every scrolling canvas of the app: the Minions cards, the
Tavern shops and the best-order rows.

The canvas moves by single pixels (yscrollincrement 1) to the offset this keeps; an event that would push
past either end changes nothing and draws nothing. Scrolling by other means (the scroll bar, keys) is
picked up at the next event. The canvas's scroll region is the list's height.
"""

import tkinter as tk

from .. import compat
from ..scroll_offset import Offset, touchpad_pixels, wheel_pixels


def tk_version(widget):
    """The Tk actually running (e.g. 8.6 or 9.0), not the one tkinter was built against."""
    try:
        major, minor = str(widget.tk.eval("package provide Tk")).split(".")[:2]
        return float(f"{major}.{minor}")
    except (tk.TclError, ValueError):
        return float(tk.TkVersion)


class FingerScroll:
    def __init__(self, canvas):
        self.canvas = canvas
        self.offset = Offset()
        self.version = tk_version(canvas)
        self.mac = compat.IS_MAC
        canvas.configure(yscrollincrement=1)
        for name in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            canvas.bind(name, self._wheel)
        if self.version >= 8.7:   # Tk 9: a trackpad's two-finger scroll, in pixels (its only event)
            try:
                canvas.bind("<TouchpadScroll>", self._touchpad)
            except tk.TclError:
                pass

    def _wheel(self, event):
        button = event.num if event.num in (4, 5) else None
        self.scroll(wheel_pixels(event.delta, self.version, self.mac, button))
        return "break"

    def _touchpad(self, event):
        self.scroll(touchpad_pixels(event.delta))
        return "break"

    def _content(self):
        try:
            _, top, _, bottom = (float(v) for v in str(self.canvas.cget("scrollregion")).split())
        except ValueError:   # no scroll region: nothing to scroll
            return 0.0
        return bottom - top

    def scroll(self, pixels):
        """Move the list `pixels` down (negative: up), clamped at both ends."""
        canvas = self.canvas
        content, view = self._content(), max(canvas.winfo_height(), 1)
        shown = canvas.canvasy(0)
        if abs(shown - self.offset.top) >= 1:   # moved by the scroll bar or a key since the last event
            self.offset.go_to(shown, content, view)
        if self.offset.move(pixels, content, view) and content > 0:
            canvas.yview_moveto(round(self.offset.top) / content)
