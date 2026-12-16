"""The Battle tab: pick two warbands, get win odds or one battle's play-by-play (text only)."""

import tkinter as tk
from tkinter import ttk

from ..combat import Battle
from ..models import DataError
from ..simulate import DEFAULT_RUNS, run_many, summary_lines
from .copyable import read_only_text
from .widgets import PAD, button_row, guarded, number_box, read_int

MAX_RUNS = 100000  # keeps a mistyped number from freezing the window for minutes


class BattleTab(ttk.Frame):
    def __init__(self, parent, library, prompts):
        super().__init__(parent, padding=PAD)
        self.library = library
        self.side_a = tk.StringVar()
        self.side_b = tk.StringVar()
        self.runs = tk.StringVar(value=str(DEFAULT_RUNS))
        top = ttk.Frame(self)
        top.pack(fill="x")
        self.pickers = []
        for label, var in [("Warband A", self.side_a), ("Warband B", self.side_b)]:
            ttk.Label(top, text=label).pack(side="left")
            box = ttk.Combobox(top, textvariable=var, state="readonly", width=20)
            box.pack(side="left", padx=(PAD, PAD * 3))
            self.pickers.append(box)
        ttk.Label(top, text="Battles").pack(side="left")
        number_box(top, self.runs, 1, MAX_RUNS, width=8).pack(side="left", padx=PAD)
        button_row(self, [("Win odds", guarded(prompts, self.win_odds)),
                          ("Watch one battle", guarded(prompts, self.watch_one))]
                   ).pack(anchor="w", pady=PAD)
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.output = read_only_text(body, height=8, width=60, wrap="word")
        bar = ttk.Scrollbar(body, orient="vertical", command=self.output.yview)
        self.output.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.output.pack(side="left", fill="both", expand=True)
        self.refresh()

    def refresh(self):
        names = sorted(self.library.warbands, key=str.lower)
        for box, var in zip(self.pickers, (self.side_a, self.side_b)):
            box["values"] = names
            if var.get() not in names:
                var.set("")

    def show(self, lines):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("end", "\n".join(lines))
        self.output.configure(state="disabled")

    def text(self):
        return self.output.get("1.0", "end").strip()

    def _picked(self):
        if not self.side_a.get() or not self.side_b.get():
            raise DataError("Pick warband A and warband B first.")
        return self.library.warbands[self.side_a.get()], self.library.warbands[self.side_b.get()]

    def win_odds(self):
        warband_a, warband_b = self._picked()
        runs = read_int(self.runs, "Battles")
        if not 1 <= runs <= MAX_RUNS:
            raise DataError(f"Battles must be from 1 to {MAX_RUNS}.")
        stats = run_many(self.library.minions, warband_a, warband_b, runs,
                         scripts=self.library.scripts, player_cards=self.library.player_cards)
        self.show(summary_lines(stats, f"A ({warband_a.name})", f"B ({warband_b.name})"))

    def watch_one(self):
        warband_a, warband_b = self._picked()
        result = Battle(self.library.minions, warband_a, warband_b, keep_log=True,
                        scripts=self.library.scripts,
                        player_cards=self.library.player_cards).run()
        ending = (f"Result: stopped on a program error ({result.error}); not a tie" if result.error
                  else "Result: tie" if result.winner is None
                  else f"Result: {result.winner} wins and deals {result.damage} damage")
        self.show(result.log + ["", ending])
