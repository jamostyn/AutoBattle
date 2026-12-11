"""Is the game running, and what should the overlay do about it. No window, standard library only.

``compat.list_programs()`` asks the system for the running programs (``ps`` on Mac and Linux,
``tasklist`` on Windows: no permissions needed), ``program_names()`` reads its text and
``game_running()`` says whether one of them is Hearthstone. ``AutoOverlay`` is the rule: when the game starts the overlay opens,
when it quits the overlay closes, an overlay the user closes by hand stays closed until the
game next starts, and a setting turns all of it off. The window code (``gui/app_shell.py``)
only calls ``check()`` every few seconds and gives it the real actions; tests give fakes.
"""

import csv
import io

from . import compat

GAME_NAMES = ("hearthstone", "hearthstone.exe")  # the whole program name, not "Hearthstone Deck Tracker"
CHECK_SECONDS = 5


def program_names(output, windows):
    """Names of the running programs in the text ``ps`` / ``tasklist`` printed: lower case, without
    the folder in front. ``ps -axo comm=`` prints one path per line (names may hold spaces);
    ``tasklist /FO CSV /NH`` prints a CSV row per program, the name first."""
    if windows:
        return [row[0].strip().lower() for row in csv.reader(io.StringIO(output)) if row]
    return [line.strip().rsplit("/", 1)[-1].lower() for line in output.splitlines() if line.strip()]


def game_running(listing=compat.list_programs, windows=compat.IS_WIN):
    """True / False; None when the program list could not be read (callers then change nothing).
    listing: returns the system's program list text (tests pass a fake)."""
    output = listing()
    if output is None:
        return None
    names = program_names(output, windows)
    return any(name in GAME_NAMES for name in names)


class AutoOverlay:
    """The overlay's open / close rule. ``check()`` is called every few seconds.

    enabled: returns True while the setting is on.
    game: returns True / False / None (see game_running).
    is_open, open, close: the overlay's real actions."""

    def __init__(self, enabled, game, is_open, open, close):
        self.enabled, self.game, self.is_open, self.open, self.close = enabled, game, is_open, open, close
        self.was_running = False  # the game's state at the last look made while the setting was on

    def check(self):
        """One look. Returns "opened", "closed" or None (nothing changed)."""
        if not self.enabled():
            self.was_running = False  # turning it on while the game runs counts as the game starting
            return None
        running = self.game()
        if running is None:  # could not look: keep what we know
            return None
        started, quit_ = running and not self.was_running, self.was_running and not running
        self.was_running = running
        if started and not self.is_open():
            self.open()
            return "opened"
        if quit_ and self.is_open():
            self.close()
            return "closed"
        return None
