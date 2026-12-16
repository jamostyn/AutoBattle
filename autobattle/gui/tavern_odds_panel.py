"""The Odds page of the Tavern tab: exact odds for every minion, and one minion over time.

Only draws. Every number and every text comes from tavern.py / tavern_odds.py (exact
maths, no window). The settings (tier, lobby, Duos, cards taken) are not kept here:
`context()` (given by the tab) returns the current ones as a tavern_odds.OddsContext
or raises DataError; a bad box shows as a line of text on this page, never a pop-up.
Simulator's own numbers (docs/TAVERN_RULES.md), not real-game odds.
"""

import tkinter as tk
from tkinter import ttk

from .. import tavern, tavern_odds as odds
from ..models import DataError
from .copyable import CopyableStatus, SelectableText
from .widgets import PAD, fill_table, make_table, number_box

MAIN_COLUMNS = [("name", "Minion", 180), ("tier", "Tier", 45), ("types", "Types", 150),
                ("copies", "Copies in pool", 90), ("one", "Next refresh", 90),
                ("within", "Within N refreshes", 120), ("expected", "Refreshes until first seen", 160)]
TIER_COLUMNS = [("tier", "Tavern tier", 80), ("copies", "Copies", 60), ("slots", "Shop size", 70),
                ("one", "Next refresh", 90), ("within", "Within N", 90), ("expected", "Refreshes until seen", 130)]
TURN_COLUMNS = [("turn", "Turn", 45), ("gold", "Gold", 45), ("spend", "On refreshes", 85),
                ("shops", "Shops", 50), ("tier", "Tier", 40), ("this", "This turn", 90), ("end", "By end of turn", 110)]
ROLL_COLUMNS = [("k", "Refresh", 70), ("by", "Seen by then", 110)]
MAX_ROLLS = 200
MAX_TURNS = 30


class OddsPanel(ttk.Frame):
    """Table of every minion plus three small tables for the minion picked in it."""

    def __init__(self, parent, context):
        super().__init__(parent, padding=PAD)
        self.context = context
        self.rows = []                      # OddsRows of the current settings
        self.sort_field, self.descending = "one", True
        self.search = tk.StringVar()
        self.within = tk.StringVar(value="5")
        self.turns = tk.StringVar(value="10")
        self.tiers_text = tk.StringVar()
        self.spend_text = tk.StringVar()
        self.status = tk.StringVar(value="Loading the card list ...")
        self.picked = tk.StringVar(value="Pick a minion above to see its odds by tier, turn and refresh.")
        self.gold_text = tk.StringVar()
        self._layout()
        self.search.trace_add("write", lambda *_: self._show_rows())

    def _layout(self):
        ttk.Label(self, text="SIMULATOR'S RULES: exact odds under the model in docs/TAVERN_RULES.md. The pool numbers "
                             "(copies per tier) are UNCHECKED, not read from the game; these are not odds seen in real games.",
                  wraplength=800, justify="left").pack(anchor="w")
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(PAD, 0))
        ttk.Label(bar, text="Search (name, type, tier)").pack(side="left")
        ttk.Entry(bar, textvariable=self.search, width=22).pack(side="left", padx=PAD)
        ttk.Label(bar, text="Refreshes (N)").pack(side="left")
        number_box(bar, self.within, 1, MAX_ROLLS, width=5).pack(side="left", padx=PAD)
        ttk.Button(bar, text="Update", command=self.refresh).pack(side="left")
        CopyableStatus(self, textvariable=self.status, wraplength=800, justify="left").pack(anchor="w")
        self.within.trace_add("write", lambda *_: self.refresh())
        frame, self.table = make_table(self, MAIN_COLUMNS, height=4)
        frame.pack(fill="both", expand=True, pady=(PAD, 0))
        for key in odds.ROW_FIELDS:       # the column keys are the engine's sort fields
            self.table.heading(key, command=lambda f=key: self._sort_by(f))
        self.table.bind("<<TreeviewSelect>>", lambda _: self.refresh_picked())
        SelectableText(self, textvariable=self.picked, font=("TkDefaultFont", 10, "bold")).pack(anchor="w", pady=(PAD, 0))
        # The three views of the picked minion are pages of one notebook: only the tallest sets the size.
        lower = self.lower = ttk.Notebook(self)
        lower.pack(fill="both", expand=True)
        tier_page = ttk.Frame(lower, padding=PAD)
        lower.add(tier_page, text="By tavern tier")
        self.tier_table = self._small(tier_page, "By tavern tier (where it can appear)", TIER_COLUMNS, 3)
        turn_box = ttk.Frame(lower, padding=PAD)
        lower.add(turn_box, text="By turn")
        ttk.Label(turn_box, text="By turn (ASSUMPTIONS below; docs/TAVERN_RULES.md section 8)").pack(anchor="w")
        fields = ttk.Frame(turn_box)
        fields.pack(fill="x")
        ttk.Label(fields, text="Turns").grid(row=0, column=0, sticky="w")
        number_box(fields, self.turns, 1, MAX_TURNS, width=4).grid(row=0, column=1, sticky="w", padx=PAD)
        ttk.Label(fields, text="Tier by turn").grid(row=0, column=2, sticky="w")
        ttk.Entry(fields, textvariable=self.tiers_text, width=22).grid(row=0, column=3, sticky="we", padx=PAD)
        ttk.Label(fields, text="Gold on refreshes").grid(row=0, column=4, sticky="w")
        ttk.Entry(fields, textvariable=self.spend_text, width=22).grid(row=0, column=5, sticky="we", padx=PAD)
        SelectableText(turn_box, textvariable=self.gold_text, wraplength=800, justify="left").pack(anchor="w")
        ttk.Label(turn_box, text="Comma lists, one number per turn; the last repeats. Blank tiers = the rules' default; "
                                 "blank gold = ALL of each turn's gold on refreshes. Each turn also has the free shop.",
                  wraplength=800, justify="left").pack(anchor="w")
        frame, self.turn_table = make_table(turn_box, TURN_COLUMNS, height=3)
        frame.pack(fill="both", expand=True)
        for var in (self.tiers_text, self.spend_text, self.turns):
            var.trace_add("write", lambda *_: self.refresh_picked())
        roll_page = ttk.Frame(lower, padding=PAD)
        lower.add(roll_page, text="By refresh number")
        self.roll_table = self._small(roll_page, "By refresh number (seen at least once by then)", ROLL_COLUMNS, 3)

    def _small(self, parent, title, columns, height):
        ttk.Label(parent, text=title).pack(anchor="w")
        frame, table = make_table(parent, columns, height=height)
        frame.pack(fill="both", expand=True)
        return table

    # --- data -----------------------------------------------------------
    def _read(self, var, label, low, high):
        try:
            value = int(var.get())
        except ValueError:
            raise DataError(f"{label} must be a whole number.") from None
        if not low <= value <= high:
            raise DataError(f"{label} must be from {low} to {high}.")
        return value

    def refresh(self, *_):
        """Rebuild the table from the tab's current settings."""
        try:
            ctx = self.context()
            n = self._read(self.within, "N", 1, MAX_ROLLS)
            pool = tavern.build_pool(ctx.cards, ctx.rules, ctx.tier, ctx.lobby)
            slots = tavern.slots_for(ctx.rules, ctx.tier)
            self.rows = odds.odds_table(pool, slots, ctx.hidden, n)
            self.status.set(f"Tier {ctx.tier}: {len(self.rows)} minions, {pool.total} copies, {slots} per shop, "
                            f"lobby {', '.join(ctx.lobby)}, {ctx.hidden} copies taken by others.")
            self.gold_text.set("Assumed: " + odds.gold_curve_text(ctx.rules) + ".")
        except DataError as problem:
            self.rows = []
            self.status.set(str(problem))
        self._show_rows()
        self.refresh_picked()

    def _show_rows(self):
        keep = self.table.selection()
        rows = odds.sort_rows(odds.filter_rows(self.rows, self.search.get()), self.sort_field, self.descending)
        fill_table(self.table, [(r.card_id, odds.row_values(r)) for r in rows], keep[0] if keep else None)
        if self.rows and not rows:
            self.status.set("No minion matches that search.")

    def _sort_by(self, field):
        self.descending = not self.descending if field == self.sort_field else field in ("one", "within", "copies")
        self.sort_field = field
        self._show_rows()

    def refresh_picked(self):
        """Fill the three small tables for the picked minion (cleared when none or a setting is bad)."""
        for table in (self.tier_table, self.turn_table, self.roll_table):
            fill_table(table, [])
        chosen = self.table.selection()
        if not chosen or not self.rows:
            return
        try:
            ctx = self.context()
            card_id = chosen[0]
            n = self._read(self.within, "N", 1, MAX_ROLLS)
            turns = self._read(self.turns, "Turns", 1, MAX_TURNS)
            tiers = odds.parse_numbers(self.tiers_text.get(), "Tier by turn")
            spend = odds.parse_numbers(self.spend_text.get(), "Gold on refreshes")
            pool = tavern.build_pool(ctx.cards, ctx.rules, ctx.tier, ctx.lobby)
            by_tier = odds.odds_by_tier(ctx.cards, ctx.rules, card_id, ctx.lobby, ctx.hidden, n)
            by_turn = odds.odds_by_turn(ctx.cards, ctx.rules, card_id, ctx.lobby, turns, tiers, spend, ctx.hidden)
            copies = pool.copies.get(card_id, 0)
            by_roll = tavern.odds_by_roll(pool.total, copies, tavern.slots_for(ctx.rules, ctx.tier), n, ctx.hidden)
        except DataError as problem:
            self.picked.set(str(problem))
            return
        self.picked.set(f"{pool.cards[card_id].name}. The refresh-number table uses the tab's tier ({ctx.tier}); "
                        "the tier and turn tables use their own tiers.")
        fill_table(self.tier_table, [(str(t.tier), odds.tier_values(t)) for t in by_tier])
        fill_table(self.turn_table, [(str(t.turn), odds.turn_values(t)) for t in by_turn])
        fill_table(self.roll_table, [(str(k), (k, odds.pct(v))) for k, v in enumerate(by_roll, 1)])
