"""Back and Forward for the main window.

A place is the tab and, where it matters, what is picked on it: the minion, player card, warband,
the Tavern page and the minion picked on the Odds page, the game log read and the game or turn
chosen in it. `history.History` keeps the list; this file decides what a place is, records one
only when the person moves (a tab click, a pick with the mouse or the arrow keys), and shows one
again. Reloads, filters, the overlay opening and a log being read by the program record nothing.
Each tab's part is a `Spot`: how to read its place, show one, tell whether it still exists, and
which widgets' picks count. The battle replay window, dialogs and the overlay have no part in this."""

import time
from pathlib import Path
from tkinter import ttk

from .. import compat
from ..history import History
from .widgets import PAD

SETTLE_MS = 400   # after the last arrow key, the pick has settled and becomes a step


class Spot:
    """One tab's part. get() -> what is picked (comparable, or None); show(detail, done) shows it and
    calls done() when finished (later, if it needs a background read); exists(detail) -> still there;
    watch: widgets whose picks by the person count; pages: notebooks inside the tab whose page changes
    count; connect(note): hooks anything else the tab does by the person's own act (note() records)."""

    def __init__(self, get=lambda: None, show=lambda detail, done: done(), exists=lambda detail: True,
                 watch=(), pages=(), connect=None):
        self.get, self.show, self.exists = get, show, exists
        self.watch, self.pages, self.connect = tuple(watch), tuple(pages), connect


class Navigator:
    def __init__(self, root, notebook, spots, history=None, keys=None):
        """spots: {tab widget: Spot}. Packs a bar with Back and Forward above the notebook."""
        self.root, self.notebook = root, notebook
        self.spots = {str(tab): spot for tab, spot in spots.items()}
        self.history = history or History()
        self._later = None
        self.bar = ttk.Frame(root)
        self.bar.pack(side="top", fill="x", padx=PAD, pady=(PAD, 0), before=notebook)
        self.back_button = ttk.Button(self.bar, text="Back", command=self.back)
        self.forward_button = ttk.Button(self.bar, text="Forward", command=self.forward)
        self.back_button.pack(side="left")
        self.forward_button.pack(side="left", padx=PAD)
        notebook.bind("<<NotebookTabChanged>>", lambda _: self.note(), add="+")
        for spot in self.spots.values():
            for widget in spot.watch:
                widget.bind("<ButtonRelease-1>", lambda _: self.note(grouped=True), add="+")
                widget.bind("<KeyRelease>", lambda _: self._settle_later(), add="+")
            for book in spot.pages:
                book.bind("<<NotebookTabChanged>>", lambda _: self.note(), add="+")
            if spot.connect:
                spot.connect(self.note)
        back_key, forward_key = keys or compat.navigation_keys()
        root.bind(back_key, self._key(self.back), add="+")   # on the main window only: dialogs and the overlay have their own
        root.bind(forward_key, self._key(self.forward), add="+")
        self.history.visit(self.place_now())
        self.update_buttons()

    # --- reading ---------------------------------------------------------
    def place_now(self):
        tab = str(self.notebook.select())
        spot = self.spots.get(tab)
        return tab, spot.get() if spot else None

    def exists(self, place):
        tab, detail = place
        spot = self.spots.get(tab)
        return tab in [str(t) for t in self.notebook.tabs()] and (spot is None or spot.exists(detail))

    def note(self, grouped=False):
        """The person moved: record where they are now. grouped: a pick, which joins the picks just before it."""
        place = self.place_now()
        self.history.visit(place, group=place[0] if grouped else None, now=time.monotonic())
        self.update_buttons()

    def _settle_later(self):
        if self._later is not None:
            self.root.after_cancel(self._later)
        self._later = self.root.after(SETTLE_MS, lambda: (setattr(self, "_later", None), self.note(grouped=True)))

    # --- moving ----------------------------------------------------------
    def back(self):
        self._go(self.history.back(self.exists))

    def forward(self):
        self._go(self.history.forward(self.exists))

    def _key(self, move):
        def run(_event):
            move()
            return "break"
        return run

    def _go(self, place):
        if place is None:
            self.update_buttons()
            return
        tab, detail = place
        self.history.hush()   # what this makes the windows send (selections, tab changes) arrives later: not steps
        finished = [False]

        def done():
            if not finished[0]:
                finished[0] = True
                self.root.after_idle(self._finish)
        try:
            self.notebook.select(tab)
            spot = self.spots.get(tab)
            if spot is None:
                done()
            else:
                spot.show(detail, done)
        except Exception:
            done()
            raise

    def _finish(self):
        self.history.unhush()
        self.update_buttons()

    def update_buttons(self):
        for button, can in ((self.back_button, self.history.can_back), (self.forward_button, self.history.can_forward)):
            button.state(["!disabled"] if can(self.exists) else ["disabled"])


# --- each tab's part --------------------------------------------------------
def table_spot(table):
    """A table (Minions, Player cards): the picked row's id."""
    def show(detail, done):
        table.selection_set(detail if detail is not None else ())
        if detail is not None:
            table.see(detail)
        done()
    return Spot(lambda: table.selection()[0] if table.selection() else None, show,
                lambda detail: detail is None or table.exists(detail), watch=[table])


def warbands_spot(tab):
    def picked():
        chosen = tab.names.curselection()
        return tab.names.get(chosen[0]) if chosen else None

    def show(detail, done):
        tab.current_name = detail
        tab.refresh()   # the same redraw as after any change: the list and the board follow current_name
        done()
    return Spot(picked, show, lambda detail: detail is None or detail in tab.library.warbands, watch=[tab.names])


def tavern_spot(tab):
    """The Tavern page, and on the Odds page the minion picked in its table."""
    def get():
        page = tab.pages.index(tab.pages.select())
        picked = tab.odds_panel.table.selection()
        return page, picked[0] if page == 1 and picked else None

    def show(detail, done):
        page, picked = detail
        tab.pages.select(page)
        table = tab.odds_panel.table
        table.selection_set(picked if picked is not None else ())
        if picked is not None:
            table.see(picked)
        done()
    return Spot(get, show, lambda detail: detail[1] is None or tab.odds_panel.table.exists(detail[1]),
                watch=[tab.odds_panel.table], pages=[tab.pages])


def replay_spot(tab):
    """The game log being looked at and the game or turn chosen in it. A log no longer being looked at
    is read again (in the background) when its place is shown."""
    def get():
        chosen = tab.tree.selection()
        return (str(tab.read_path) if tab.read_path else None), chosen[0] if chosen else None

    def show(detail, done):
        path, item = detail

        def choose():
            if item is not None and tab.tree.exists(item):
                tab.tree.selection_set(item)
                tab.tree.see(item)
            elif item is None:
                tab.tree.selection_set(())
            done()
        if path is None or path == str(tab.read_path):
            choose()
        else:
            tab.read_log(Path(path), then=choose)

    def exists(detail):
        path, item = detail
        if path is None:
            return True
        if path == str(tab.read_path):
            return item is None or tab.tree.exists(item)
        return Path(path).exists()
    return Spot(get, show, exists, watch=[tab.tree], connect=lambda note: setattr(tab, "after_read", note))


def main_spots(minions, players, warbands, tavern, replay):
    """Every tab's part; Battle and Game versions have only the tab itself."""
    spots = {minions: table_spot(minions.table), players: table_spot(players.table),
             warbands: warbands_spot(warbands), tavern: tavern_spot(tavern), replay: replay_spot(replay)}
    return spots
