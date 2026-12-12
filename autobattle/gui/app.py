"""The main window: seven tabs (Minions, Player cards, Warbands, Battle, Game versions, Game replay, Tavern) and program start."""

import tkinter as tk
import traceback
from tkinter import messagebox, ttk

from ..card_file import BUILDS_DIR
from ..catalog_minions import add_from_card_data
from ..custom import load_scripts
from ..library import DEFAULT_PATH, Library
from ..models import DataError
from . import app_identity
from .app_shell import AppShell
from .battle_tab import BattleTab
from .log_saver import LogSaver
from .minions_tab import MinionsTab
from .player_cards_tab import PlayerCardsTab
from .replay_tab import ReplayTab
from .tavern_tab import TavernTab
from .versions_tab import VersionsTab
from .warbands_tab import WarbandsTab
from .widgets import PAD, Prompts

MIN_SIZE = (1000, 600)  # smallest window that shows the Warbands tab's three columns


def build_app(root, library, prompts, builds_folder=BUILDS_DIR, replay_options=None, tavern_options=None):
    """Fill root with the tabs. Returns the notebook (tests look inside it).
    builds_folder: where per-build card files live (tests pass an empty one).
    replay_options: keyword arguments for the Game replay tab (tests pass fake logs).
    tavern_options: keyword arguments for the Tavern tab (tests pass fake cards)."""
    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=PAD, pady=PAD)
    warbands = WarbandsTab(notebook, library, prompts)
    battle = BattleTab(notebook, library, prompts)

    def library_changed():
        players.refresh()
        warbands.refresh()
        battle.refresh()
        versions.refresh()

    versions = VersionsTab(notebook, library, prompts, folder=builds_folder)
    minions = MinionsTab(notebook, library, prompts, on_change=library_changed)
    players = PlayerCardsTab(notebook, library, prompts, on_change=library_changed)
    replay = ReplayTab(notebook, prompts, **(replay_options or {}))
    tavern = TavernTab(notebook, prompts, **(tavern_options or {}))
    for tab, label in [(minions, "Minions"), (players, "Player cards"), (warbands, "Warbands"),
                       (battle, "Battle"), (versions, "Game versions"), (replay, "Game replay"),
                       (tavern, "Tavern")]:
        notebook.add(tab, text=label)
    notebook.bind("<<NotebookTabChanged>>", lambda _: library_changed())
    return notebook


def main(path=DEFAULT_PATH):
    app_identity.set_name()  # before Tk exists
    root = tk.Tk()
    app_identity.set_icon(root, app_identity.APP_NAME)
    root.minsize(*MIN_SIZE)
    prompts = Prompts(root)

    def unexpected(kind, value, trace):
        # Any error that is not a DataError is a bug: show it instead of dying silently.
        messagebox.showerror("Unexpected error", "".join(traceback.format_exception(kind, value, trace)),
                             parent=root)
    root.report_callback_exception = unexpected
    try:
        library = Library.load(path)
    except DataError as problem:
        messagebox.showerror("Problem", str(problem), parent=root)
        root.destroy()
        return 1
    try:
        library.scripts = load_scripts()
    except DataError as problem:  # a broken effect file should not stop the app
        messagebox.showerror("Problem with an effect file", str(problem), parent=root)
    try:
        problems = add_from_card_data(library)  # the card catalog's minions, in memory (never saved)
    except DataError as problem:  # the Minions list then shows only the user's own minions
        problems = [str(problem)]
    if problems:
        shown = "\n".join(problems[:5]) + (f"\n... and {len(problems) - 5} more" if len(problems) > 5 else "")
        messagebox.showwarning("Problem with the card data", shown, parent=root)
    LogSaver().save()  # copy the game's logs before the game deletes old ones (log_archive.py)
    notebook = build_app(root, library, prompts)
    shell = AppShell(root, prompts, notebook)
    root.after(500, shell.start)
    root.mainloop()
    return 0
