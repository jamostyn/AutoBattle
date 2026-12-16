"""Game versions tab: card files per game build, and what changed between two builds."""

import tkinter as tk
from tkinter import ttk

from ..card_file import (BUILDS_DIR, _fetch, build_path, compare_cards, download_build, load_cards,
                         saved_builds)
from ..models import DataError
from .copyable import CopyableStatus
from .widgets import PAD, in_background, button_row, fill_table, guarded, make_table, selected_id



class VersionsTab(ttk.Frame):
    """Builds seen in imported warbands or saved as card files, a download
    button for missing card files, and a comparison of two builds."""

    def __init__(self, parent, library, prompts, folder=BUILDS_DIR, fetch=_fetch):
        super().__init__(parent, padding=PAD)
        self.library, self.prompts, self.folder, self.fetch = library, prompts, folder, fetch
        self.loaded = {}  # build -> card id -> CardInfo, read once per build
        self.older, self.newer = tk.StringVar(), tk.StringVar()
        self.only_mine = tk.BooleanVar(value=True)
        self.status = tk.StringVar()
        self._layout()
        self.refresh()

    def _layout(self):
        ttk.Label(self, text="Game versions (build numbers) from your imported warbands and saved "
                             "card files.", foreground="gray", wraplength=600, justify="left").pack(anchor="w")
        frame, self.build_table = make_table(self, [("build", "Build", 90), ("file", "Card file", 110),
                                                    ("warbands", "Imported warbands", 140)], height=5)
        frame.pack(fill="x", pady=PAD)
        button_row(self, [("Download card file", guarded(self.prompts, self.download_selected))]).pack(anchor="w")
        pick = ttk.Frame(self)
        pick.pack(anchor="w", pady=PAD)
        for column, (label, var) in enumerate([("Older", self.older), ("Newer", self.newer)]):
            ttk.Label(pick, text=label).grid(row=0, column=2 * column, padx=(0, PAD))
            box = ttk.Combobox(pick, textvariable=var, state="readonly", width=10)
            box.grid(row=0, column=2 * column + 1, padx=(0, PAD))
            setattr(self, f"{label.lower()}_box", box)
        ttk.Checkbutton(pick, text="Only cards in my library", variable=self.only_mine).grid(
            row=0, column=4, padx=(0, PAD))
        ttk.Button(pick, text="Compare", command=guarded(self.prompts, self.compare)).grid(row=0, column=5)
        CopyableStatus(self, textvariable=self.status, foreground="gray", wraplength=600,
                  justify="left").pack(anchor="w")
        frame, self.change_table = make_table(self, [("name", "Card", 200), ("changes", "What changed", 400)])
        frame.pack(fill="both", expand=True)

    # --- Builds ---------------------------------------------------------------
    def builds(self):
        """build -> number of imported warbands from it; saved card files count too."""
        counts = {build: 0 for build in saved_builds(self.folder)}
        for warband in self.library.warbands.values():
            if warband.build is not None:
                counts[warband.build] = counts.get(warband.build, 0) + 1
        return dict(sorted(counts.items()))

    def refresh(self):
        builds = self.builds()
        saved = set(saved_builds(self.folder))
        fill_table(self.build_table, [(str(b), (b, "saved" if b in saved else "missing", n))
                                      for b, n in builds.items()])
        choices = [str(b) for b in sorted(saved)]
        # Keep the user's picks while they are valid and different; otherwise
        # offer oldest vs newest.
        keep = self.older.get() in choices and self.newer.get() in choices \
            and self.older.get() != self.newer.get()
        for box, var, default in ((self.older_box, self.older, 0), (self.newer_box, self.newer, -1)):
            box.configure(values=choices)
            if not keep:
                var.set(choices[default] if choices else "")

    def download_selected(self, background=True):
        build = int(selected_id(self.build_table, "a build"))
        if build in saved_builds(self.folder):
            raise DataError(f"The card file for build {build} is already saved.")
        self.status.set(f"Downloading the card file for build {build} ...")
        if not background:
            self._downloaded(build, self._download(build))
            return
        in_background(self, lambda: download_build(build, self.folder, self.fetch),
                      lambda value, error: self._downloaded(build, error))

    def _download(self, build):
        """Runs in the background thread: touches no widgets. Returns the error, if any."""
        try:
            download_build(build, self.folder, self.fetch)
        except DataError as problem:
            return problem
        return None

    def _downloaded(self, build, problem):
        if problem is not None:
            self.status.set("")
            self.prompts.error(str(problem))
            return
        self.status.set(f"Saved the card file for build {build}.")
        self.refresh()

    # --- Comparing ------------------------------------------------------------
    def cards(self, build):
        if build not in self.loaded:
            self.loaded[build] = load_cards(build_path(build, self.folder))
        return self.loaded[build]

    def compare(self):
        if not self.older.get() or not self.newer.get():
            raise DataError("Download the card files of two builds first.")
        older, newer = int(self.older.get()), int(self.newer.get())
        if older == newer:
            raise DataError("Pick two different builds.")
        only = None
        if self.only_mine.get():
            only = set(self.library.card_ids) | set(self.library.player_card_ids)
        changes = compare_cards(self.cards(older), self.cards(newer), only)
        fill_table(self.change_table, [(c.card_id, (c.name, "; ".join(c.changes))) for c in changes])
        mine = " in your library" if only is not None else ""
        self.status.set(f"{len(changes)} Battlegrounds card(s){mine} differ between build {older} "
                        f"and build {newer}.")
        return changes
