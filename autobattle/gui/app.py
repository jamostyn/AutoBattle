"""The main window: Back and Forward, seven tabs (Minions, Player cards, Warbands, Battle, Tavern, Game versions,
Game replay) and program start."""

import hashlib
import importlib
import importlib.util
import sys
import tkinter as tk
import traceback
from contextlib import contextmanager
from pathlib import Path
from tkinter import ttk

from .. import card_data_check, compat, old_names, paths, settings
from ..card_file import BUILDS_DIR
from ..catalog_minions import add_from_card_data
from ..custom import load_scripts
from ..library import DEFAULT_PATH, Library
from ..models import DataError
from . import app_identity
from .app_shell import AppShell
from .battle_tab import BattleTab
from .copyable import copy_everywhere, show_message
from .log_saver import LogSaver
from .minions_tab import MinionsTab
from .navigation import Navigator, main_spots
from .player_cards_tab import PlayerCardsTab
from .replay_tab import ReplayTab
from .tavern_tab import TavernTab
from .versions_tab import VersionsTab
from .warbands_tab import WarbandsTab
from .widgets import PAD, Prompts
from .window_fit import fit_window

DEV_PART = "autobattle.gui.dev_only"   # experimental features: never in a released copy


def add_dev_features(shell):
    """Dev mode: the dev-only part adds its features to the open app. A copy without that part (released)
    says so and runs as released. Returns True when the features were added."""
    if importlib.util.find_spec(DEV_PART) is None:
        print("This copy has no dev features (a released copy): running as released.", file=sys.stderr)
        return False
    importlib.import_module(DEV_PART).install(shell)
    return True

START_SIZE = (1100, 680)  # the size the window opens at, cut to the screen; its smallest size comes from its content


def build_app(root, library, prompts, builds_folder=BUILDS_DIR, replay_options=None, tavern_options=None,
              preferences=None):
    """Fill root with the tabs and a Back / Forward bar above them. Returns the notebook (tests look inside it;
    its `navigator` is the Back / Forward part).
    builds_folder: where per-build card files live (tests pass an empty one).
    replay_options: keyword arguments for the Game replay tab (tests pass fake logs).
    tavern_options: keyword arguments for the Tavern tab (tests pass fake cards).
    preferences: the saved choices (settings.Settings; the app's one copy, shared with its shell); none: nothing saved."""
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
    minions = MinionsTab(notebook, library, prompts, on_change=library_changed, preferences=preferences)
    players = PlayerCardsTab(notebook, library, prompts, on_change=library_changed)
    replay = ReplayTab(notebook, prompts, **(replay_options or {}))
    tavern = TavernTab(notebook, prompts, **(tavern_options or {}))
    # Tabs in three groups: what you build (Minions, Player cards, Warbands), what simulates
    # (Battle, Tavern), what comes from real games (Game versions, Game replay).
    for tab, label in [(minions, "Minions"), (players, "Player cards"), (warbands, "Warbands"),
                       (battle, "Battle"), (tavern, "Tavern"), (versions, "Game versions"),
                       (replay, "Game replay")]:
        notebook.add(tab, text=label)

    def tab_changed(_):
        library_changed()
        if notebook.select() == str(replay):
            replay.refresh()   # a game played since the app started shows up without "Look again"
    notebook.bind("<<NotebookTabChanged>>", tab_changed)
    notebook.navigator = Navigator(root, notebook, main_spots(minions, players, warbands, tavern, replay))
    return notebook


ALREADY_OPEN = ("Autobattler Helper is already open, so it wasn't opened a second time: two windows would save over "
                "each other's minions and warbands. Look for its window (or close it first).")
CLOSING_S = 5   # a copy that is just closing (a restart after an update) gets this long to finish


@contextmanager
def only_copy(path, wait_s=CLOSING_S):
    """True inside while this is the only open copy working on this library, else False. When the system can't
    say (no lock possible there), True: ``Library.save`` still never writes over what another copy saved."""
    name = hashlib.sha256(str(Path(path).resolve()).encode("utf-8")).hexdigest()[:16]
    lock = compat.only_one(paths.state_path(f"open-{name}.lock"), wait_s)
    try:
        lock.__enter__()
    except BlockingIOError:
        yield False
        return
    except OSError:
        yield True
        return
    try:
        yield True
    finally:
        lock.__exit__(None, None, None)


def main(path=DEFAULT_PATH, dev=False):
    """dev: also the experimental features (`--dev`; gui/dev_only, left out of released copies)."""
    with only_copy(path) as alone:
        if alone:
            return run(path, dev)
    root = tk.Tk()
    root.withdraw()
    show_message(root, app_identity.APP_NAME, ALREADY_OPEN)
    root.destroy()
    return 0


def run(path, dev=False):
    app_identity.set_name()  # before Tk exists
    root = tk.Tk()
    app_identity.set_icon(root, app_identity.APP_NAME)
    copy_everywhere(root)   # right-click Copy on every label of every window
    prompts = Prompts(root)

    def unexpected(kind, value, trace):
        # Any error that is not a DataError is a bug: show it instead of dying silently.
        show_message(root, "Unexpected error", "Something went wrong inside Autobattler Helper. The details below "
                     "can be copied (Copy) and sent.\n\n" + "".join(traceback.format_exception(kind, value, trace)))
    root.report_callback_exception = unexpected
    try:
        library = Library.load(path)
    except DataError as problem:
        show_message(root, "Problem", str(problem))
        root.destroy()
        return 1
    try:
        library.scripts = load_scripts()
    except DataError as problem:  # a broken effect file should not stop the app
        show_message(root, "Problem with an effect file", str(problem))
    try:
        # the card catalog's minions, in memory (never saved)
        problems = add_from_card_data(library, paths.state_path(old_names.FILE_NAME))
    except Exception as problem:  # whatever it is, the app starts: the Minions list then may show only the user's own
        problems = [str(problem) if isinstance(problem, DataError)
                    else f"The card data couldn't be loaded ({type(problem).__name__}: {problem})."]
        loaded = False
    else:
        loaded = bool(library.catalog)
    card_data_check.told_at_start(loaded)
    saver = LogSaver()   # the ONE saver: the window shows its problems (AppShell.refresh_notice)
    saver.save()  # copy the game's logs before the game deletes old ones (log_archive.py)
    preferences = settings.Settings()   # the ONE copy: two would save over each other's choices
    notebook = build_app(root, library, prompts, preferences=preferences)
    shell = AppShell(root, prompts, notebook, card_problems=problems, preferences=preferences, saver=saver)
    library.on_aside = shell.saved_aside
    if dev:
        add_dev_features(shell)
    fit_window(root, START_SIZE)   # smallest size = what the tabs and bars ask for, re-measured while it runs
    root.after(500, shell.start)
    root.mainloop()
    return 0
