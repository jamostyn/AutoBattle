"""Windows that never hide or overlap anything (the workspace rule).

One home for the rule, used by every window of the app:
- the smallest size of a window is what its content asks for (`winfo_req*`), measured once the content
  exists and again whenever it changes (`refit`, called every few hundred ms by `keep_fitted`), and never
  larger than the screen: content that needs more has to wrap or scroll (`ScrollArea`, `mirror_text`);
- typed sizes are only a starting size, capped to the screen (`fit_window(preferred=...)`);
- a divider cannot be dragged past its pane's smallest size (`limit_panes`).
Tests set `FORCED_SCREEN` to pretend the laptop screen is 1280 x 720."""

import tkinter as tk
from tkinter import ttk

from .copyable import read_only_text, set_text
from .finger_scroll import STEP_PX, scroll_area

SCREEN_MARGIN = (40, 100)   # pixels of the screen left for title bar, taskbar or dock
MIN_CAP = (320, 240)        # a screen reported smaller than this is not believed
POLL_MS = 400               # how often a window checks whether its content asks for another size


FORCED_SCREEN = None   # tests set (1280, 720): the small laptop screen every window must fit


def screen_size(window):
    return FORCED_SCREEN or (window.winfo_screenwidth(), window.winfo_screenheight())


def screen_cap(window):
    """The largest size a window may ask for on this screen."""
    width, height = screen_size(window)
    return max(MIN_CAP[0], width - SCREEN_MARGIN[0]), max(MIN_CAP[1], height - SCREEN_MARGIN[1])


def smallest(window):
    """What the content asks for, cut to the screen."""
    window.update_idletasks()
    cap_w, cap_h = screen_cap(window)
    return min(window.winfo_reqwidth(), cap_w), min(window.winfo_reqheight(), cap_h)


def fit_window(window, preferred=None):
    """Make `window` no smaller than its content, and start at `preferred` (width, height) if given,
    both capped to the screen. Keeps measuring while the window lives. Returns the smallest size."""
    width, height = smallest(window)
    window.minsize(width, height)
    cap_w, cap_h = screen_cap(window)
    want_w, want_h = preferred or (width, height)
    window.geometry(f"{max(width, min(want_w, cap_w))}x{max(height, min(want_h, cap_h))}")
    keep_fitted(window)
    return width, height


def refit(window):
    """Measure the content again: a new smallest size, and a bigger window if the old one is now too
    small. True if the smallest size changed."""
    try:
        width, height = smallest(window)
        if (width, height) == tuple(window.minsize()):
            return False
        window.minsize(width, height)
        if window.winfo_viewable() and (window.winfo_width() < width or window.winfo_height() < height):
            window.geometry(f"{max(window.winfo_width(), width)}x{max(window.winfo_height(), height)}")
    except tk.TclError:   # the window closed meanwhile
        return False
    return True


def keep_fitted(window):
    """Run `refit` every POLL_MS while the window exists."""
    def check():
        try:
            if not window.winfo_exists():
                return
        except tk.TclError:
            return
        refit(window)
        window._fit_job = window.after(POLL_MS, check)

    def stop(event):
        if event.widget is window and getattr(window, "_fit_job", None) is not None:
            window.after_cancel(window._fit_job)
            window._fit_job = None
    window._fit_job = window.after(POLL_MS, check)
    window.bind("<Destroy>", stop, add="+")


def nudge_onto_screen(window):
    """Move a window (never resize it) so none of it hangs off the screen. For windows that size
    themselves, like the overlay. Does nothing for a widget that is not a top-level window."""
    if window.winfo_class() != "Toplevel":
        return
    window.update_idletasks()
    screen_w, screen_h = screen_size(window)
    x = min(window.winfo_x(), screen_w - window.winfo_reqwidth())
    y = min(window.winfo_y(), screen_h - window.winfo_reqheight())
    x, y = max(x, 0), max(y, 0)
    if (x, y) != (window.winfo_x(), window.winfo_y()):
        window.geometry(f"+{x}+{y}")


def limit_panes(paned):
    """A tk.PanedWindow whose panes can never be dragged smaller than what they hold."""
    seen = {}   # only touch a pane whose smallest size changed: re-setting it can send the window events again

    def apply(_event=None):
        horizontal = str(paned.cget("orient")) == "horizontal"
        for name in paned.panes():
            name = str(name)   # some Tk versions hand back Tcl objects, which cannot be dictionary keys
            child = paned.nametowidget(name)
            least = child.winfo_reqwidth() if horizontal else child.winfo_reqheight()
            if seen.get(name) != least:
                seen[name] = least
                paned.paneconfigure(child, minsize=least)
    paned.bind("<Configure>", apply, add="+")
    paned.after_idle(apply)


def label_width(values, least=10):
    """Characters a drop-down needs to show its longest choice whole."""
    return max([least, *(len(str(value)) + 2 for value in values)])


class ScrollArea(ttk.Frame):
    """A frame (`body`) whose long content scrolls, never cutting what is beside it. The area asks for
    the body's width and, up to `max_height`, its height; beyond that a scrollbar appears. Buttons that must
    stay visible go outside the area. When the area is bigger than the body, the body is stretched to fill it.
    With `max_width` it also asks for at most that width and scrolls sideways beyond it (a wide table in a
    narrow pane)."""

    def __init__(self, parent, max_height=400, max_width=None):
        super().__init__(parent)
        self.max_height, self.max_width = max_height, max_width
        self.canvas = tk.Canvas(self, highlightthickness=0, width=1, height=1, yscrollincrement=STEP_PX)
        scroll_area(self.canvas)   # wheel and trackpad anywhere over the content (the body sits inside the canvas)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.bar.set)
        if max_width is not None:
            self.across = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
            self.canvas.configure(xscrollcommand=self.across.set)
            self.across.pack(side="bottom", fill="x")
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas)
        self._item = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self._asked = self._stretched = None   # last values set: setting the same again can loop the events
        self.body.bind("<Configure>", lambda _: self.measure())
        self.canvas.bind("<Configure>", lambda _: self.stretch())

    def stretch(self):
        size = (max(self.canvas.winfo_width(), self.body.winfo_reqwidth()),
                max(self.canvas.winfo_height(), self.body.winfo_reqheight()))
        if size != self._stretched:
            self._stretched = size
            self.canvas.itemconfigure(self._item, width=size[0], height=size[1])

    def measure(self):
        """Ask for the body's size (height capped); called when the body changes."""
        width, height = self.body.winfo_reqwidth(), self.body.winfo_reqheight()
        if (width, height) != self._asked:
            self._asked = (width, height)
            asked = width if self.max_width is None else min(width, self.max_width)
            self.canvas.configure(width=asked, height=min(height, self.max_height),
                                  scrollregion=(0, 0, width, height))
            self.stretch()


def mirror_text(parent, variable, height=4, width=40):
    """A small read-only text box that shows a string variable and scrolls when it is long.
    Returns the frame to place; `frame.text` is the Text."""
    frame = ttk.Frame(parent)
    text = frame.text = read_only_text(frame, height=height, width=width, wrap="word")
    bar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True)

    def show(*_):
        set_text(text, variable.get())
    variable.trace_add("write", show)
    show()
    return frame
