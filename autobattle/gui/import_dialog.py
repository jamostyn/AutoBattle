"""The window for importing a combat from the game log as two warbands."""

import tkinter as tk
from pathlib import Path
from tkinter import ttk

from ..card_effects import CATALOG_PATH, load_catalog, usable_catalog
from ..card_file import DEFAULT_PATH as CARD_FILE, load_cards
from ..game_log import read_combats
from ..importer import import_combat, minion_from_log, unmapped_cards
from ..log_archive import all_logs
from ..live import prepare
from ..models import DataError
from .copyable import CopyableStatus
from .widgets import PAD, in_background, button_row, fill_table, guarded, make_table, selected_id

COMBAT_COLUMNS = [("game", "Game", 50), ("combat", "Combat", 60), ("time", "Time", 80),
                  ("you", "You", 150), ("opponent", "Opponent", 150)]
CARD_COLUMNS = [("card", "Game card", 220), ("id", "Card id", 140), ("minion", "Your minion", 200)]
CREATE_NEW = "(create from log)"


def side_label(side):
    return f"tier {side.tier}, {len(side.minions)} minions"


class ImportDialog(ttk.Frame):
    """on_imported(names) runs after warbands are saved; on_close() closes the window."""

    def __init__(self, parent, library, prompts, on_imported=None, on_close=None, logs=None,
                 card_file=CARD_FILE, catalog_file=CATALOG_PATH):
        super().__init__(parent)
        self.library, self.prompts = library, prompts
        self.on_imported = on_imported or (lambda names: None)
        self.on_close = on_close or (lambda: None)
        self.combats, self.card_names = [], {}
        self.card_file, self.cards = card_file, None  # cards: loaded with the first log
        self.catalog_file, self.catalog = catalog_file, {}  # written card effects, loaded with them
        self.log_path = tk.StringVar()
        self.status = tk.StringVar(value="Pick a log and press Read log.")
        self.label = tk.StringVar()
        self.choice = tk.StringVar()
        self.logs = [str(p) for p in (all_logs() if logs is None else logs)]
        if self.logs:
            self.log_path.set(self.logs[0])
        self._layout()

    # --- Layout -------------------------------------------------------------
    def _layout(self):
        g = lambda action: guarded(self.prompts, action)
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Game log").pack(side="left")
        ttk.Combobox(top, textvariable=self.log_path, values=self.logs, width=40).pack(side="left", padx=PAD)
        ttk.Button(top, text="Browse...", command=self.browse).pack(side="left")
        ttk.Button(top, text="Read log", command=g(self.read_in_background)).pack(side="left", padx=PAD)
        CopyableStatus(self, textvariable=self.status, foreground="gray", wraplength=600,
                  justify="left").pack(anchor="w", pady=PAD)
        bottom = ttk.Frame(self)   # packed before the tables: when space is short they shrink, the buttons stay
        bottom.pack(side="bottom", fill="x")
        frame, self.table = make_table(self, COMBAT_COLUMNS, height=5)
        frame.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda _: self._combat_chosen())
        cards = ttk.LabelFrame(self, text="Match game cards to your minions", padding=PAD)
        cards.pack(fill="both", expand=True, pady=PAD)
        frame, self.card_table = make_table(cards, CARD_COLUMNS, height=4)
        frame.pack(fill="both", expand=True)
        pick = ttk.Frame(cards)
        pick.pack(fill="x", pady=(PAD, 0))
        ttk.Label(pick, text="Selected card is").pack(side="left")
        self.choice_box = ttk.Combobox(pick, textvariable=self.choice, state="readonly", width=30)
        self.choice_box.pack(side="left", padx=PAD)
        ttk.Button(pick, text="Match", command=g(self.match_selected)).pack(side="left")
        ttk.Label(bottom, text="Warband name").pack(side="left")
        ttk.Entry(bottom, textvariable=self.label, width=30).pack(side="left", padx=PAD)
        button_row(bottom, [("Import as two warbands", g(self.import_selected)),
                            ("Close", self.on_close)]).pack(side="right")

    # --- Reading ------------------------------------------------------------
    def browse(self):
        path = self.prompts.open_file("Choose a Power.log")
        if path:
            self.log_path.set(path)

    def _path(self):
        path = Path(self.log_path.get().strip())
        if not path.is_file():
            raise DataError(f"No log file at {path}. On a Mac the game's logs are in "
                            "/Applications/Hearthstone/Logs/<session>/Power.log.")
        return path

    def read_in_background(self):
        """Big logs take seconds; read in a thread so the window stays usable."""
        path = self._path()
        self.status.set(f"Reading {path.name} ...")
        def done(value, error):
            if error is not None:
                self.status.set("")
                self.prompts.error(str(error))
            else:
                self.show_combats(*value)
        in_background(self, lambda: self._read(path), done)

    def read_now(self):
        """Same as Read log, without a thread (for tests and small logs)."""
        self.show_combats(*self._read(self._path()))

    def _read(self, path):
        """The log's combats and card names; also loads the card file once.
        Runs in the background thread, so it touches no widgets."""
        if self.cards is None:
            self.cards = load_cards(self.card_file)
            self.catalog = usable_catalog(self.cards, load_catalog(self.catalog_file))[0]
        return read_combats(path)

    def names(self):
        """card id -> name: the card file's names, else the log's."""
        return {**self.card_names, **{c: info.name for c, info in (self.cards or {}).items()}}

    def show_combats(self, combats, card_names):
        self.combats, self.card_names = combats, card_names
        fill_table(self.table, [(str(i), (c.game, c.number, c.time[:8], side_label(c.you),
                                          side_label(c.opponent)))
                                for i, c in enumerate(combats)])
        found = (f"{len(combats)} Battlegrounds combat(s) found. Pick one."
                 if combats else "No Battlegrounds combats in this log.")
        self.status.set(found + ("" if self.cards else
                                 f" No card file at {self.card_file}: match cards by hand."))
        self._show_cards()

    # --- Matching cards -----------------------------------------------------
    def chosen(self):
        return self.combats[int(selected_id(self.table, "a combat"))]

    def _combat_chosen(self):
        combat = self.chosen()
        self.label.set(f"Game {combat.game} combat {combat.number}")
        if self.cards:
            made, filled = prepare(combat, self.library, self.cards, self.catalog)
            if filled:
                self.library.save()
            if made or filled:
                self.status.set(f"Added {len(made)} minion(s) and player card(s) from the card "
                                f"file; {len(filled)} got effects from the effect catalog.")
        self._show_cards()

    def _show_cards(self):
        chosen = self.table.selection()
        sides = []
        if chosen:
            combat = self.combats[int(chosen[0])]
            sides = [combat.you, combat.opponent]
        cards = sorted({m.card_id for side in sides for m in [*side.minions, *side.hand]})
        missing = set(unmapped_cards(sides, self.library))
        names = self.names()
        fill_table(self.card_table, [(card, (names.get(card, "?"), card,
                                        "NOT MATCHED" if card in missing else self.library.card_ids[card]))
                                for card in cards])
        self.choice_box["values"] = [CREATE_NEW] + sorted(self.library.minions, key=str.lower)
        self.choice.set(CREATE_NEW)

    def _logged(self, card):
        combat = self.chosen()
        return next(m for side in (combat.you, combat.opponent)
                    for m in [*side.minions, *side.hand] if m.card_id == card)

    def match_selected(self):
        card = selected_id(self.card_table, "a game card")
        if self.choice.get() == CREATE_NEW:
            minion_from_log(self._logged(card), self.names().get(card, card), self.library)
        else:
            self.library.card_ids[card] = self.choice.get()
            self.library.save()
        self._show_cards()

    # --- Importing ----------------------------------------------------------
    def import_selected(self):
        combat = self.chosen()
        missing = unmapped_cards([combat.you, combat.opponent], self.library)
        if missing:
            raise DataError(f"Match every game card first ({len(missing)} left, marked NOT MATCHED).")
        label = self.label.get().strip() or f"Game {combat.game} combat {combat.number}"
        names = import_combat(combat, self.library, label, self.names())
        self.status.set("Saved warbands: " + " and ".join(names))
        self.on_imported(names)
