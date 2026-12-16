"""The overlay's own best-order search: for the newest fight, one `best_order.Search` at a time on a background
thread (the battles themselves run in helper programs, order_crew.py). No window here: the overlay calls `follow`
once a second and reads `state` and `answer`; nothing waits, nothing is drawn from the thread.

A new fight, the setting switched off, or a Best order window being open stops the search that is running (one
helper crew at a time); a failed search leaves a note and nothing else."""

import threading

from .. import order_text
from ..best_order import BETTER, NO_MATTER, Search, answer_of

IDLE, WORKING, DONE, FAILED = "", "working", "done", "failed"


class Run:
    """One search and its thread. The thread only runs the search and sets `ended` / `error`."""

    def __init__(self, search, target):
        self.search, self.target = search, target
        self.ended, self.error, self.answer = False, "", None
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            self.search.run()
        except Exception as problem:   # whatever the fight's file or the helpers did: the overlay stays usable
            self.error = f"{type(problem).__name__}: {problem}"
        self.ended = True

    def stop(self):
        self.search.stop()


class AutoOrder:
    def __init__(self, search=Search, answer=answer_of):
        """search, answer: replaced in tests."""
        self._make, self._answer = search, answer
        self.run = None

    def follow(self, path, key, on, blocked=False):
        """One look, on the window's thread. path, key: the newest fight (None: no fight yet); on: the setting;
        blocked: the Best order window is open, so no second search starts."""
        target = (path, tuple(key)) if path is not None and key is not None and on else None
        if self.run is not None and self.run.target == target:
            return
        self.stop()
        if target is not None and not blocked:
            self.run = Run(self._make(path, key), target)

    @property
    def state(self):
        run = self.run
        if run is None:
            return IDLE
        if not run.ended:
            return WORKING
        if run.error or not run.search.finished or run.search.stopped:
            return FAILED
        if run.answer is None:
            run.answer = self._answer(run.search.fight, run.search.view)
        return DONE if run.answer is not None else FAILED

    @property
    def answer(self):
        return self.run.answer if self.state == DONE else None

    def stop(self):
        """End the search that is running and forget it (the setting off, a new fight, the overlay closing)."""
        if self.run is not None:
            self.run.stop()
            self.run = None


def order_lines(state, answer):
    """(the line saying how much better, [(minion name, it moves)] in the best order) for the overlay."""
    if state == WORKING:
        return order_text.WORKING, []
    if state == FAILED:
        return order_text.FAILED, []
    if state != DONE:
        return order_text.IDLE, []
    if answer.kind == BETTER:
        return order_text.better_line(answer.gain), [(card.name, place in answer.moved)
                                                     for place, card in enumerate(answer.cards)]
    return (order_text.NO_MATTER if answer.kind == NO_MATTER else order_text.ALREADY_BEST), []
