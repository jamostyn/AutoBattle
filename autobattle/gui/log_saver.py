"""Save copies of the game's logs, and a record of every game in them, without freezing a window: the work
(save_logs_and_games) runs on its own thread. One save at a time."""

import sys
import threading

from ..card_file import load_cards
from ..game_sweep import record_all
from ..log_archive import save_logs
from ..models import DataError


def save_logs_and_games():
    """Copy the game's logs, then save a record of every game in them (game_sweep.py). A problem with the
    copying does not stop the records; the first problem is raised at the end."""
    problem = None
    try:
        save_logs()
    except DataError as err:
        problem = err
    try:
        try:
            cards = load_cards()
        except DataError:
            cards = {}   # no card file: records without the lobby types
        record_all(cards=cards)
    except DataError as err:
        problem = problem or err
    if problem:
        raise problem


class LogSaver:
    """save() starts a background save unless one is still running.
    threaded=False saves at once (tests)."""

    def __init__(self, save=save_logs_and_games, threaded=True):
        self._save, self.threaded = save, threaded
        self._thread = None
        self.problem = ""   # the last save's error, "" if it went fine

    def save(self):
        if self._thread is not None and self._thread.is_alive():
            return False
        if not self.threaded:
            self._run()
            return True
        # daemon: closing the program never waits for a copy; an unfinished
        # copy is completed by the next save (it only adds missing bytes).
        self._thread = threading.Thread(target=self._run, name="save-logs", daemon=True)
        self._thread.start()
        return True

    def _run(self):
        try:
            self._save()
            self.problem = ""
        except (DataError, OSError) as err:   # any disk problem is shown, never ends the saving quietly
            self.problem = str(err)
            print(err, file=sys.stderr)
