"""The "Best order" window: the ten best left-to-right orders of your minions for one fight, under the order
really played, with pictures, the numbers and which minions to move. The question is answered by
best_order.Search on a background thread; this window looks at it on its own timer. Words: order_text.py.

The two tables are drawn on canvases: the heading and the order played stay put, the list under them scrolls.
"""

import tkinter as tk
from tkinter import font as tkfont, ttk

from .. import order_text
from ..order_text import TITLE
from ..best_order import Search, your_cards
from ..card_art import CARD
from ..order_search import Row, Tally
from .copyable import SelectableText, copyable_canvas
from .art_loader import ArtLoader
from .widgets import PAD, in_background

LOOK_MS = 300                   # how often the window looks for news (search, pictures)
PLACE_W, CELL_W = 44, 78        # the place column; one minion
PICTURE_H = 72                  # most a picture may be tall; the app's pictures come out at 60-75
LINE_H = 15                     # one line of small text under a picture
ROW_H = PICTURE_H + 3 * LINE_H + 12
HEAD_H = 22
NUMBERS = (("Win", 62), ("Tie", 62), ("Loss", 62), ("Damage", 78), ("vs played", 78))   # column, width
MOST_MINIONS = 7
MOVED, PLAIN, FAINT = "#b04a00", "#202020", "#606060"
MOVED_FILL = "#fff0dc"


_open = []   # the one "Best order" window open now, wherever it was opened from: one helper crew at a time


def open_order_window(parent, beside, orderer, prompts, path, key):
    """Open the "Best order" window for fight `key` of `path` beside `parent` (beside: widgets.open_beside;
    orderer: BestOrderWindow; tests swap both). The Game replay tab and the overlay both open it only through here.
    Returns False, and brings the open one to the front, when one is already open."""
    shown = [window for window in _open if window.winfo_exists()]
    if shown:
        shown[0].lift()
        return False
    _open[:] = [beside(parent, TITLE, lambda window, close: orderer(window, prompts, path, key, close))]
    return True


def is_open():
    """Is a "Best order" window open now (the overlay's own search then waits: one helper crew at a time)."""
    return any(window.winfo_exists() for window in _open)


class BestOrderWindow(ttk.Frame):
    """path, key: the replay file and the fight in it ((game, fight number), optionally with the time it began)."""

    preferred_size = (1000, 720)

    def __init__(self, parent, prompts, path, key, close, search=Search, art=None):
        super().__init__(parent, padding=PAD)
        self.prompts = prompts
        self.art = art or ArtLoader()
        self.search = search(path, key)
        self.cards = []
        self.running, self.timer = True, None
        self.drawn = None                    # what is on the canvases now, so nothing is redrawn for nothing
        self.progress = tk.StringVar(value="Reading the fight ...")
        self.verdict = tk.StringVar()
        self.notes = tk.StringVar()
        # sizes in pixels (negative), so the texts fit their cells on every computer
        self.small = tkfont.Font(root=self, family=tkfont.nametofont("TkDefaultFont", root=self).actual("family"), size=-11)
        self._layout(close)
        self.bind("<Destroy>", self._destroyed)
        in_background(self, self.search.run, self._ended)
        self._look()

    def _layout(self, close):
        # From the bottom up: the list gives way when the window is short, the buttons and notes never do.
        buttons = ttk.Frame(self)
        buttons.pack(side="bottom", fill="x", pady=(PAD, 0))
        self.stop_button = ttk.Button(buttons, text="Stop", command=self.stop)
        self.stop_button.pack(side="left", padx=(0, PAD))
        ttk.Button(buttons, text="Close", command=close).pack(side="left")
        SelectableText(self, textvariable=self.notes, foreground=FAINT, wraplength=900, justify="left"
                  ).pack(side="bottom", fill="x", pady=(PAD, 0))
        self.heading = ttk.Label(self, font=("TkDefaultFont", 12, "bold"))
        self.heading.pack(anchor="w")
        SelectableText(self, textvariable=self.progress).pack(anchor="w", pady=(PAD, 0))
        self.bar = ttk.Progressbar(self, mode="determinate", maximum=1.0)
        self.bar.pack(fill="x", pady=(2, PAD))
        SelectableText(self, textvariable=self.verdict, wraplength=900, justify="left", font=("TkDefaultFont", 11, "bold")
                  ).pack(fill="x")
        self.width = PLACE_W + MOST_MINIONS * CELL_W + sum(width for _, width in NUMBERS)
        self.top = tk.Canvas(self, width=self.width, height=HEAD_H + LINE_H + ROW_H, background="#eef1f6", highlightthickness=0)
        self.top.pack(anchor="w", pady=(PAD, 0))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.list = tk.Canvas(body, width=self.width, height=ROW_H, background="white", highlightthickness=0)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.list.yview)
        self.list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.list.pack(side="left", fill="both", expand=True)
        copyable_canvas(self.top)
        copyable_canvas(self.list)
        for name in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.list.bind(name, self._wheel)

    def _wheel(self, event):
        self.list.yview_scroll(-1 if (event.num == 4 or event.delta > 0) else 1, "units")

    # --- The search --------------------------------------------------------------------
    def stop(self):
        self.search.stop()
        self.stop_button.state(["disabled"])
        if self.running:
            self.progress.set("Stopping ...")

    def _look(self):
        """Show what is new; runs until the window closes (pictures may arrive after the search)."""
        self.timer = self.after(LOOK_MS, self._look)
        self.show(pictures=self.art.collect(self))

    def _ended(self, _value, error):
        self.running = False
        self.stop_button.state(["disabled"])
        if error is not None:
            self.progress.set("This fight could not be searched.")
            self.prompts.error(str(error))
            return
        self.show()

    def show(self, pictures=False):
        fight, view = self.search.fight, self.search.view
        if fight is None:
            return
        if not self.cards:
            self.cards = your_cards(fight)
            self.heading.configure(text=fight.label)
        stopped = self.search.stopped and not self.running and not view.finished
        if not self.search.stopped or not self.running:
            self.progress.set("Stopped." if stopped else order_text.progress_text(view, self.search.seconds))
        self.bar.configure(value=view.done / view.planned if view.planned else 0)
        self.verdict.set(order_text.verdict(view, stopped))
        self.notes.set("\n".join(order_text.notes(view, fight.rough, fight.duos)))
        state = (view.finished, view.fresh, [(row.order, row.place, row.tally.battles) for row in view.rows])
        if pictures or state != self.drawn:
            self.drawn = state
            self._draw(view)

    # --- Drawing -----------------------------------------------------------------------
    def _draw(self, view):
        played = view.played or Row(tuple(range(len(self.cards))), Tally())
        top, rows = self.top, self.list
        top.delete("all")
        rows.delete("all")
        self._text(top, PLACE_W / 2, 4, "Place", PLACE_W)
        self._text(top, PLACE_W + 4, 4, "Your minions, left to right", MOST_MINIONS * CELL_W, anchor="nw")
        x = PLACE_W + MOST_MINIONS * CELL_W
        for name, width in NUMBERS:
            self._text(top, x + width / 2, 4, name, width)
            x += width
        label = "As you played it" + (f": {text}" if (text := order_text.played_text(view)) else "")
        self._text(top, PLACE_W + 4, HEAD_H, label, MOST_MINIONS * CELL_W, anchor="nw", bold=True)
        self._row(top, HEAD_H + LINE_H, played, played, "")
        for number, row in enumerate(view.rows):
            y = number * ROW_H
            if number:
                rows.create_line(0, y, self.width, y, fill="#d5d8de")
            self._row(rows, y, row, played, order_text.place_text(view.rows, row))
        rows.configure(scrollregion=(0, 0, self.width, max(len(view.rows), 1) * ROW_H), yscrollincrement=ROW_H // 2)

    def _row(self, canvas, y, row, played, place):
        self._text(canvas, PLACE_W / 2, y + ROW_H / 2 - LINE_H, place, PLACE_W, bold=True)
        moving = order_text.moved(row.order)
        for at, minion in enumerate(row.order):
            self._minion(canvas, PLACE_W + at * CELL_W, y, self.cards[minion], order_text.cell_note(row.order, at),
                         at in moving)
        x = PLACE_W + MOST_MINIONS * CELL_W
        for (_, width), text in zip(NUMBERS, order_text.number_texts(row, played)):
            self._text(canvas, x + width / 2, y + ROW_H / 2 - LINE_H, text, width)
            x += width

    def _minion(self, canvas, x, y, card, note, moving):
        middle = x + CELL_W / 2
        if moving:   # the words under it say so too
            canvas.create_rectangle(x + 1, y + 2, x + CELL_W - 1, y + ROW_H - 2, fill=MOVED_FILL, outline=MOVED, width=2)
        picture = self.art.image(card.card_id, CARD, self, height=PICTURE_H) if card.card_id else None
        if picture is not None:
            canvas.create_image(middle, y + 5 + PICTURE_H / 2, image=picture)
        below = y + 5 + PICTURE_H
        self._text(canvas, middle, below, self._short(card.name), 0)
        self._text(canvas, middle, below + LINE_H, f"{card.attack}/{card.health}", 0)
        self._text(canvas, middle, below + 2 * LINE_H, note, 0, color=MOVED if moving else FAINT)

    def _text(self, canvas, x, y, text, width, anchor="n", bold=False, color=PLAIN):
        if not text:
            return
        font = (self.small.actual("family"), -12, "bold") if bold else self.small
        canvas.create_text(x, y, text=text, anchor=anchor, width=width, fill=color, font=font, justify="center")

    def _short(self, name):
        """The name cut to the cell's width, inside the outline of a minion to move."""
        if self.small.measure(name) <= CELL_W - 8:
            return name
        while name and self.small.measure(name + "…") > CELL_W - 8:
            name = name[:-1]
        return name.rstrip() + "…"

    def _destroyed(self, event):
        if event.widget is self:
            self.search.stop()
            if self.timer is not None:
                self.after_cancel(self.timer)
            self.art.stop()
