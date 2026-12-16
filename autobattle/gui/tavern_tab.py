"""Tavern tab: an endless list of simulated shops, one row per refresh.

Only draws. The shops, the tally and the scroll arithmetic come from
tavern_scroll.py (no window, seeded). The list is one canvas that draws just
the rows in view (so it stays light however far you scroll); more rows are made
when the view nears the bottom. Pictures come from the ArtLoader (a background
thread); until one arrives, or if it never does, the minion shows as a name tile.
Everything shown is the simulator's own model (docs/TAVERN_RULES.md), not real games.
"""

import random
import tkinter as tk
from tkinter import ttk

from .. import tavern, tavern_odds, tavern_scroll as ts
from ..card_art import CARD
from ..models import DataError
from .copyable import CopyableStatus, copyable_canvas
from .art_loader import ArtLoader
from .tavern_odds_panel import OddsPanel
from .widgets import PAD, guarded, in_background, number_box
from .window_fit import ScrollArea, mirror_text

ROW_H = 150          # pixels per refresh row
NUMBER_W = 70        # the refresh number column
CELL_W = 118         # one minion
ART_H = 100          # picture height
ART_POLL_MS = 250
WATCH_FILL = "#fff2a8"
TILE_FILL = "#e8e8e8"


def load_default():
    """(cards with Duos-only ones, rules) from the private files. Runs off the main thread."""
    return tavern.load_pool_cards(duos=True), tavern.load_rules()


def cell_at(x, y, count, slots):
    """(refresh number, slot index) under a canvas point, or None."""
    if x < NUMBER_W or y < 0:
        return None
    number, slot = int(y // ROW_H) + 1, int((x - NUMBER_W) // CELL_W)
    return (number, slot) if number <= count and slot < slots else None


class TavernTab(ttk.Frame):
    """Settings, a tally, and the scrolling list."""

    def __init__(self, parent, prompts, load=load_default, art=None):
        super().__init__(parent, padding=PAD)
        self.prompts = prompts
        self.load = load
        self.art = art or ArtLoader()
        self.cards = None        # all pool cards (Duos-only included), loaded on first show
        self.load_problem = None  # why the card list or the rules could not be loaded, shown on both pages
        self.rules = None
        self.feed = None
        self.watch_cards = set()
        self.watch_types = set()
        self.tier = tk.StringVar(value="3")
        self.lobby = [tk.StringVar(value=ts.RANDOM) for _ in range(ts.LOBBY_SIZE)]
        self.duos = tk.BooleanVar(value=False)
        self.hidden = tk.StringVar(value="0")
        self.seed = tk.StringVar(value="")
        self.watch_type = tk.StringVar(value="(none)")
        self.status = tk.StringVar(value="Loading the card list ...")
        self.tally_text = tk.StringVar()
        self._art_job = None
        self._layout()
        self.bind("<Destroy>", self._on_destroy)
        self._art_job = self.after(ART_POLL_MS, self._art_poll)
        in_background(self, self.load, self._loaded)

    # --- layout ---------------------------------------------------------
    def _layout(self):
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Tavern tier").pack(side="left")
        ttk.Combobox(top, textvariable=self.tier, values=list(ts.TIERS), width=3,
                     state="readonly").pack(side="left", padx=PAD)
        ttk.Checkbutton(top, text="Duos", variable=self.duos).pack(side="left", padx=PAD)
        ttk.Label(top, text="Cards taken").pack(side="left")
        number_box(top, self.hidden, 0, 500, width=5).pack(side="left", padx=PAD)
        ttk.Label(top, text="Seed").pack(side="left")
        ttk.Entry(top, textvariable=self.seed, width=10).pack(side="left", padx=PAD)
        ttk.Button(top, text="Restart", command=guarded(self.prompts, self.restart)).pack(side="left")
        types = ttk.Frame(self)
        types.pack(fill="x", pady=(PAD, 0))
        ttk.Label(types, text="Lobby types").pack(side="left")
        self.type_boxes = []
        for var in self.lobby:
            box = ttk.Combobox(types, textvariable=var, width=11, state="readonly", values=[ts.RANDOM])
            box.pack(side="left", padx=(PAD, 0))
            self.type_boxes.append(box)
        ttk.Label(types, text="Watch type").pack(side="left", padx=(PAD * 2, 0))
        self.watch_box = ttk.Combobox(types, textvariable=self.watch_type, width=11, state="readonly",
                                      values=["(none)"])
        self.watch_box.pack(side="left", padx=PAD)
        self.watch_box.bind("<<ComboboxSelected>>", lambda _: self._type_watched())
        self.pages = ttk.Notebook(self)
        self.pages.pack(fill="both", expand=True, pady=(PAD, 0))
        shops = ttk.Frame(self.pages, padding=PAD)
        self.pages.add(shops, text="Shop list")
        # The Odds page is tall (a table of every minion and the picked minion's tables): it scrolls, so the
        # window need not be as tall as the whole page.
        odds_area = ScrollArea(self.pages, max_height=240)
        self.odds_panel = OddsPanel(odds_area.body, self.odds_context)
        self.odds_panel.pack(fill="both", expand=True)
        self.pages.add(odds_area, text="Odds")
        self.pages.bind("<<NotebookTabChanged>>", lambda _: self._page_changed())
        for var in (self.tier, self.duos, self.hidden):   # the Odds page follows the boxes at once
            var.trace_add("write", lambda *_: self.odds_panel.refresh())
        CopyableStatus(shops, textvariable=self.status, wraplength=800, justify="left").pack(anchor="w")
        ttk.Label(shops, text="SIMULATED: shops drawn by the simulator's own rules (docs/TAVERN_RULES.md), "
                              "not real games. Click a minion to watch it.",
                  wraplength=800, justify="left").pack(anchor="w")
        # a long list of watched cards scrolls in its own box instead of growing the window
        mirror_text(shops, self.tally_text, height=3, width=60).pack(fill="x", pady=(PAD, 0))
        body = ttk.Frame(shops)
        body.pack(fill="both", expand=True, pady=(PAD, 0))
        self.canvas = tk.Canvas(body, background="white", highlightthickness=0, width=300, height=120)
        self.bar = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._scrolled)
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self._after_move())
        self.canvas.bind("<Button-1>", self._clicked)
        copyable_canvas(self.canvas)
        for name in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind(name, self._wheel)

    def _page_changed(self):
        if self.feed is not None:
            self._after_move()          # a canvas on a hidden page had no size

    def odds_context(self):
        """What the Odds page needs, from the boxes as they are now (DataError for a bad box).
        'random' lobby boxes are resolved with the seed box, so they match the shop list."""
        if self.cards is None:
            raise DataError(self.load_problem or "Loading the card list ...")
        try:
            hidden, tier = int(self.hidden.get()), int(self.tier.get())
            seed = int(self.seed.get().strip() or 0)
        except ValueError:
            raise DataError("Cards taken and the seed must be whole numbers.") from None
        if hidden < 0:
            raise DataError("Cards taken cannot be negative.")
        cards = [c for c in self.cards if self.duos.get() or not c.duos_only]
        lobby = ts.resolve_lobby([v.get() for v in self.lobby], ts.lobby_types_in(cards), seed)
        return tavern_odds.OddsContext(cards, self.rules, tier, lobby, hidden)

    # --- loading and restarting ----------------------------------------
    def _loaded(self, value, error):
        if error is not None:
            self._not_loaded(str(error))
            return
        cards, rules = value
        self.cards, self.rules = cards, rules
        types = ts.lobby_types_in(self.cards)
        for box in self.type_boxes:
            box.configure(values=[ts.RANDOM, *types])
        self.watch_box.configure(values=["(none)", *types])
        for box in self.type_boxes:   # settings that change the list restart it
            box.bind("<<ComboboxSelected>>", lambda _: self.restart())
        try:       # rules that lack a tier (missing or old rules file) are a message, never a crash
            self.restart()
        except DataError as problem:
            self.cards = None
            self._not_loaded(f"{problem}. Import the card data (File > Import card data) and restart.")
            return
        self.odds_panel.refresh()

    def _not_loaded(self, text):
        """The card list or the rules are unusable: say why on the list page and the Odds page."""
        self.load_problem = text
        self.status.set(text)
        self.odds_panel.refresh()

    def settings(self):
        """The Settings the boxes describe. DataError for a bad number."""
        try:
            hidden = int(self.hidden.get())
            seed_text = self.seed.get().strip()
            seed = int(seed_text) if seed_text else random.SystemRandom().randrange(10 ** 6)
        except ValueError:
            raise DataError("Cards taken and the seed must be whole numbers.") from None
        if hidden < 0:
            raise DataError("Cards taken cannot be negative.")
        return ts.Settings(int(self.tier.get()), tuple(v.get() for v in self.lobby),
                           self.duos.get(), hidden, seed)

    def restart(self):
        """Start a new list from the boxes (a blank seed picks one and shows it)."""
        if self.cards is None:
            raise DataError("The card list is not loaded yet.")
        settings = self.settings()
        cards = [c for c in self.cards if settings.duos or not c.duos_only]
        self.feed = ts.Feed(cards, self.rules, settings)
        self.seed.set(str(settings.seed))
        for var, name in zip(self.lobby, self.feed.lobby):
            var.set(name)
        self.watch_cards.clear()
        self.watch_types.clear()
        self.watch_type.set("(none)")
        self.status.set(f"Tier {settings.tier}, {self.feed.slots} minions a shop, {self.feed.pool.total} copies "
                        f"in the pool, {settings.hidden} taken, seed {settings.seed}, "
                        f"{'Duos' if settings.duos else 'solo'}. Nothing is bought or removed between refreshes.")
        self.canvas.yview_moveto(0)
        self._grow()
        self._redraw()
        self.odds_panel.refresh()

    # --- scrolling ------------------------------------------------------
    def _scrolled(self, first, last):
        self.bar.set(first, last)
        self._after_move()

    def _after_move(self):
        if self.feed is None:
            return
        if self._grow():
            return
        self._redraw()

    def _grow(self):
        """Make more rows if the view is near the end. True if it did (the redraw is done there)."""
        grew = False
        while ts.needs_more(self._top(), self._height(), ROW_H, self.feed.count):
            self.feed.ensure(self.feed.count + ts.BATCH)
            grew = True
        if grew:
            self.canvas.configure(scrollregion=(0, 0, 1, self.feed.count * ROW_H))
            self._redraw()
        return grew

    def _wheel(self, event):
        step = -1 if (event.num == 4 or event.delta > 0) else 1
        self.canvas.yview_scroll(step * 3, "units")

    def _top(self):
        return self.canvas.canvasy(0)

    def _height(self):
        return max(self.canvas.winfo_height(), ROW_H)

    # --- watching -------------------------------------------------------
    def _clicked(self, event):
        if self.feed is None:
            return
        spot = cell_at(self.canvas.canvasx(event.x), self.canvas.canvasy(event.y), self.feed.count, self.feed.slots)
        shop = self.feed.row(spot[0]) if spot else None
        if shop is None or spot[1] >= len(shop):
            return
        self.watch_cards ^= {shop[spot[1]]}
        self._redraw()

    def _type_watched(self):
        name = self.watch_type.get()
        self.watch_types = set() if name == "(none)" else {name}
        self._redraw()

    # --- drawing --------------------------------------------------------
    def _art_poll(self):
        if self.art.collect(self):
            self._redraw()
        self._art_job = self.after(ART_POLL_MS, self._art_poll)

    def _on_destroy(self, event):
        if event.widget is self:
            if self._art_job is not None:
                self.after_cancel(self._art_job)
            self.art.stop()

    def _is_watched(self, card_id):
        return card_id in self.watch_cards or bool(self.watch_types & self.feed.types_of(card_id))

    def _redraw(self):
        feed, canvas = self.feed, self.canvas
        canvas.delete("all")
        if feed is None:
            return
        first, last = ts.rows_in_view(self._top(), self._height(), ROW_H, feed.count)
        for number in range(first, last + 1):
            self._draw_row(number, (number - 1) * ROW_H)
        self._write_tally()

    def _draw_row(self, number, y):
        canvas, feed = self.canvas, self.feed
        canvas.create_text(NUMBER_W - 8, y + ROW_H // 2, anchor="e", text=f"#{number}", font=("TkDefaultFont", 11, "bold"))
        canvas.create_line(0, y + ROW_H - 1, 5000, y + ROW_H - 1, fill="#dddddd")
        shop = feed.row(number)
        if shop is None:
            canvas.create_text(NUMBER_W + 8, y + ROW_H // 2, anchor="w", fill="#888888",
                               text="(older rows dropped to keep the list light)")
            return
        for slot, card_id in enumerate(shop):
            self._draw_cell(card_id, NUMBER_W + slot * CELL_W, y)

    def _draw_cell(self, card_id, x, y):
        canvas, card = self.canvas, self.feed.pool.cards[card_id]
        if self._is_watched(card_id):
            canvas.create_rectangle(x + 1, y + 1, x + CELL_W - 2, y + ROW_H - 3, fill=WATCH_FILL, outline="")
        picture = self.art.image(card_id, CARD, self, height=ART_H)
        centre = x + CELL_W // 2
        if picture is not None:
            canvas.create_image(centre, y + 4, anchor="n", image=picture)
        else:
            canvas.create_rectangle(x + 14, y + 4, x + CELL_W - 14, y + 4 + ART_H, fill=TILE_FILL, outline="#bbbbbb")
            canvas.create_text(centre, y + 4 + ART_H // 2, text=card.name, width=CELL_W - 30)
        canvas.create_text(centre, y + ART_H + 12, text=card.name, font=("TkDefaultFont", 9), width=CELL_W - 6)
        canvas.create_text(centre, y + ART_H + 34, font=("TkDefaultFont", 9),
                           text=f"T{card.tier}  {card.attack}/{card.health}")

    def _write_tally(self):
        feed = self.feed
        lines = [f"SIMULATED refreshes so far: {feed.count}"]
        for line in feed.tally(self.watch_cards, self.watch_types):
            lines.append(f"{line.label}: in {line.rows_hit} refreshes ({line.rate:.1%}), exact chance per refresh "
                         f"{line.exact_rate:.1%}; copies per refresh {line.copies_per_row:.2f}, exact {line.exact_copies:.2f}")
        self.tally_text.set("\n".join(lines))
