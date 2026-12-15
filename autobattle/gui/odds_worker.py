"""The overlay's background odds work: one thread, one combat at a time.

`submit` hands over the newest combat; a combat still being worked on is stopped
(it keeps the numbers so far) and one waiting is dropped, so the thread always
works on the newest. A second look at the combat being worked on (the real fight entities, a
refined combat) waits for the first estimate to finish instead of stopping it. The window never
waits: it reads the entries' snapshots on its own timer. The work itself is live_odds.simulate_entry.
"""

import threading

from ..live_odds import STAGES, simulate_entry


class OddsWorker:
    def __init__(self, cards, catalog, stages=STAGES, seed=None):
        self.cards, self.catalog, self.stages, self.seed = cards, catalog, stages, seed
        self._cond = threading.Condition()
        self._job = None        # (entry, combat, names) waiting for the thread
        self._busy = False
        self._running = None    # (entry, combat) being worked on
        self._closing = False
        self._thread = None

    def submit(self, entry, combat, names):
        with self._cond:
            if self._closing:
                return
            self._job = (entry, combat, names)  # also what tells a running job to stop
            if self._thread is None:
                self._thread = threading.Thread(target=self._loop, daemon=True)
                self._thread.start()
            self._cond.notify_all()

    def _newer_or_closing(self):
        """True when the running job should end: closing, or a job for another combat (or a newer second
        look) is waiting. A second look at an entry whose first estimate is still running does not stop it."""
        if self._closing:
            return True
        if self._job is None:
            return False
        running = self._running
        return not (running and self._job[0] is running[0] and not getattr(running[1], "stage", ""))

    def _loop(self):
        while True:
            with self._cond:
                while self._job is None and not self._closing:
                    self._cond.wait()
                if self._closing:
                    return
                (entry, combat, names), self._job = self._job, None
                self._busy, self._running = True, (entry, combat)
            simulate_entry(entry, combat, self.cards, self.catalog, names, self.stages, self.seed,
                           stop=self._newer_or_closing)
            with self._cond:
                self._busy, self._running = False, None
                self._cond.notify_all()

    def wait_idle(self, timeout=30):
        """Block until nothing is waiting or running (tests). True if it got idle in time."""
        with self._cond:
            return self._cond.wait_for(lambda: self._job is None and not self._busy, timeout)

    def close(self):
        with self._cond:
            self._closing = True
            self._cond.notify_all()
