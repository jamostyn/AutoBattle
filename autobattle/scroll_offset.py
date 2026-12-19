"""Scrolling that follows the fingers (workspace rule "Scrolling and gestures follow the fingers exactly"),
without a window: one pixel offset, moved by each wheel or trackpad event's own amount and clamped at both
ends, so pushing past the top or bottom does nothing and the view never moves back and forth.

`gui/finger_scroll.py` binds this to the canvases drawn as lists (cards, shops, rows), which move by single
pixels. Every other scroll area (frames that scroll, tables, lists, text boxes, the battle drawing) uses the
workspace's shared scroll part through `finger_scroll.scroll_area`: whole steps of about a line.

What the events carry (Tk's own bindings use the same units):
- Tk 9 (any platform) and Windows: <MouseWheel> delta is 120 per wheel notch (finer on some mice).
- Tk 8.6 on a Mac: <MouseWheel> delta is in lines (a trackpad sends many small ones).
- Tk 9 on a Mac: a trackpad sends <TouchpadScroll> with the pixels moved packed in its delta (x in the
  high 16 bits, y in the low 16), and no <MouseWheel> for the same gesture.
- Linux (X11): <Button-4> up and <Button-5> down, one notch each.
"""

from workspace_shared import use_part

_shared = use_part("scroll", "autobattle")   # the workspace's scroll part: <TouchpadScroll> decoding

NOTCH = 120            # <MouseWheel> delta of one notch where deltas are scaled (Windows, Tk 9)
NOTCH_PX = 60          # pixels one wheel notch moves
LINE_PX = 16           # pixels one line moves (Tk 8.6 on a Mac: delta counts lines)


def wheel_pixels(delta, tk_version, mac, button=None):
    """Pixels to move (positive = down the list) for one wheel event: `delta` its %D, `tk_version` Tk's
    version as a float (tkinter.TkVersion), `mac` True on macOS, `button` 4 or 5 for X11's wheel buttons.
    The unit comes from the Tk version and platform, never from the size of the delta."""
    if button in (4, 5):
        return -NOTCH_PX if button == 4 else NOTCH_PX
    if mac and tk_version < 8.7:
        return -delta * LINE_PX
    return -delta * NOTCH_PX / NOTCH


def touchpad_pixels(delta):
    """Pixels to move (positive = down) for one Tk 9 <TouchpadScroll> event: its vertical part, signed."""
    return -_shared.touchpad_dy(int(delta))


class Offset:
    """How far a list is scrolled, in pixels, never outside 0 .. content - view."""

    def __init__(self):
        self.top = 0.0

    @staticmethod
    def limit(content, view):
        return max(float(content) - float(view), 0.0)

    def move(self, pixels, content, view):
        """Add `pixels`, clamped. True if the offset changed (False: draw nothing)."""
        return self.go_to(self.top + pixels, content, view)

    def go_to(self, top, content, view):
        """Set the offset (clamped). True if it changed."""
        new = min(max(float(top), 0.0), self.limit(content, view))
        if new == self.top:
            return False
        self.top = new
        return True
