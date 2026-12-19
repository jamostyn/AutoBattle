"""Mouse wheel and trackpad scrolling for Tk windows: one part for every project (the user asked for
gesture scrolling in every Mac app, built once).

Tk 9 on a Mac sends two-finger trackpad scrolling only as <TouchpadScroll> (x and y pixels packed
in %D), never as <MouseWheel>; a window that binds only the wheel ignores gestures. Windows gives
the wheel in multiples of 120.

    from workspace_shared import scroll
    scroll.add(tree)                                  # a Treeview, Listbox, Text, Canvas ...
    scroll.add(pane_frame, lambda n: canvas.yview_scroll(n, "units"), step_px=20)

An area scrolls when the pointer is over it or anything inside it (the innermost added area wins).
A widget whose own class already scrolls for that event (e.g. ttk's Treeview wheel) is left to it.
The arithmetic (wheel_units, touchpad_dy, touchpad_units) needs no window; tkinter is never
imported here.
"""
from __future__ import annotations

STEP_PX = 20                    # trackpad pixels per scroll step (about one line)
EVENTS = ("<MouseWheel>", "<TouchpadScroll>")   # Tk 9 turns X11 buttons 4 / 5 into <MouseWheel>


# -- the arithmetic (no window) --------------------------------------------------------------------

def wheel_units(delta, windowing):
    """Scroll steps for one mouse-wheel event: a Mac ('aqua') gives small deltas (Tk 9: 120 per
    notch), Windows multiples of 120. Positive delta = scroll up = negative steps."""
    if delta == 0:
        return 0
    if windowing == "win32" or abs(delta) >= 120:
        steps = int(delta / 120) or (1 if delta > 0 else -1)
    else:
        steps = delta
    return -steps


def touchpad_dy(delta):
    """Vertical pixels of one <TouchpadScroll> event: %D packs x in the high 16 bits and y in the
    low 16, signed (Tk's own tk::PreciseScrollDeltas). Positive = scroll up."""
    low = delta & 0xFFFF
    return low if low < 0x8000 else low - 0x10000


def touchpad_units(delta, carry, step_px=STEP_PX):
    """(scroll steps, pixels left over) for one trackpad event: pixels add up until a whole step,
    so slow two-finger moves still scroll."""
    total = carry - touchpad_dy(delta)
    steps = int(total / step_px)
    return steps, total - steps * step_px


def steps_for(sequence, delta, windowing, carry, step_px=STEP_PX):
    """(steps, new carry) for one event of any kind in EVENTS."""
    if sequence == "<TouchpadScroll>":
        return touchpad_units(delta, carry, step_px)
    return wheel_units(delta, windowing), carry


# -- the window part -------------------------------------------------------------------------------

class _Area:
    def __init__(self, widget, scroll, step_px):
        self.widget, self.scroll, self.step_px, self.carry = widget, scroll, step_px, 0


_AREAS = []                     # every added area, all windows (dead ones dropped as met)
_MARK = "::workspace_shared_scroll"   # Tcl variable: this interpreter's bind_all is in place


def _alive(widget):
    try:
        return bool(widget.winfo_exists())
    except Exception:
        return False


def _native(widget, sequence):
    """True when the widget's own class already scrolls for this event (leave it to Tk)."""
    try:
        return bool(widget.bind_class(widget.winfo_class(), sequence))
    except Exception:
        return False


def _area_at(areas, widget):
    """The innermost added area holding the widget, else None."""
    while widget is not None:
        for area in areas:
            if area.widget is widget:
                return area
        widget = getattr(widget, "master", None)
    return None


def _handle(sequence, event):
    _AREAS[:] = [a for a in _AREAS if _alive(a.widget)]
    try:
        under = event.widget.winfo_containing(event.x_root, event.y_root)
    except Exception:           # a menu, a widget being destroyed, a Tk-internal window
        return
    area = _area_at(_AREAS, under)
    if area is None or (under is area.widget and _native(area.widget, sequence)):
        return
    windowing = area.widget.tk.call("tk", "windowingsystem")
    steps, area.carry = steps_for(sequence, getattr(event, "delta", 0) or 0, windowing, area.carry, area.step_px)
    if steps:
        area.scroll(steps)


def add(widget, scroll=None, step_px=STEP_PX):
    """Scroll `widget` (and whatever is inside it) with the mouse wheel and trackpad gestures.

    scroll(steps): positive = down; default widget.yview_scroll(steps, "units"). step_px: trackpad
    pixels per step (about one line or row). Areas go when their widget does.
    """
    if scroll is None:
        scroll = lambda steps: widget.yview_scroll(steps, "units")  # noqa: E731
    _AREAS.append(_Area(widget, scroll, step_px))
    if widget.tk.getboolean(widget.tk.call("info", "exists", _MARK)):     # bind_all is per Tk interpreter; the mark dies with it
        return
    widget.tk.call("set", _MARK, 1)
    for sequence in EVENTS:
        try:
            widget.bind_all(sequence, lambda e, s=sequence: _handle(s, e), add="+")
        except Exception:       # Tk 8.6 has no <TouchpadScroll> (a trackpad is <MouseWheel> there)
            pass
