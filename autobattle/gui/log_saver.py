"""Save copies of the game's logs without freezing a window: the copying
(log_archive.save_logs) runs on its own thread. One save at a time."""

import sys
import threading

from ..log_archive import save_logs
from ..models import DataError


class LogSaver:
    """save() starts a background save unless one is still running.
    threaded=False saves at once (tests)."""

    def __init__(self, save=save_logs, threaded=True):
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
        except DataError as err:
            self.problem = str(err)
            print(err, file=sys.stderr)
