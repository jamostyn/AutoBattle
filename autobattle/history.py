"""A list of places a person has been, with Back and Forward, like a browser's. No window code.

A place is any value that can be compared (a tuple, a string, ...). The program that uses this
decides what a place is and when to record one; this only keeps the order:

- visit(place) records a new place and drops everything that was ahead (the old Forward steps).
  The place already shown is not recorded twice, and nothing is recorded while quiet() is open
  (the program moving by itself, for example while it restores a place).
- Picks that belong together (the same `group`, less than BURST_SECONDS apart, nothing ahead)
  replace each other instead of adding steps, so running through a list is one step.
- back() / forward() move one step and return the place to show, or None when there is nowhere to
  go. A `valid` function can be passed: places it rejects (deleted, filtered out) are stepped over,
  and so are places equal to the one shown. Moving never changes the places themselves.
"""

import time
from contextlib import contextmanager

LIMIT = 200       # the oldest places are forgotten past this many
BURST_SECONDS = 2.0   # picks of one group closer together than this are one step


class History:
    def __init__(self, limit=LIMIT):
        self.limit = limit
        self.places = []
        self.index = -1      # where we are in places; -1 = nothing recorded yet
        self._quiet = 0
        self._group = None   # the group and time of the place shown, for collapsing a burst of picks
        self._stamp = 0.0

    @property
    def current(self):
        return self.places[self.index] if self.places else None

    def hush(self):
        """From now on visit() records nothing (the program is moving by itself), until unhush().
        Calls nest. For a move whose after-effects arrive later (a window's queued events), call
        unhush() when they have been handled."""
        self._quiet += 1

    def unhush(self):
        self._quiet = max(0, self._quiet - 1)

    @contextmanager
    def quiet(self):
        """hush() and unhush() around a block."""
        self.hush()
        try:
            yield
        finally:
            self.unhush()

    def visit(self, place, group=None, now=None):
        """Record a new place. Returns True if it was recorded (or replaced the last one of its burst).
        group: None, or a name for picks that belong together; now: the time (default: the clock)."""
        if self._quiet or (self.places and place == self.current):
            return False
        now = time.monotonic() if now is None else now
        last = self.index == len(self.places) - 1
        if group is not None and last and group == self._group and now - self._stamp < BURST_SECONDS:
            self.places[self.index] = place          # the same burst: this pick replaces the last one
            if self.index > 0 and self.places[self.index - 1] == place:
                del self.places[self.index]          # ... and it is where the burst began: no step at all
                self.index -= 1
        else:
            del self.places[self.index + 1:]         # going somewhere new drops the Forward steps
            self.places.append(place)
            if len(self.places) > self.limit:
                del self.places[0]
            self.index = len(self.places) - 1
        self._group, self._stamp = group, now
        return True

    def _target(self, step, valid):
        """Index of the nearest place in that direction that is valid and not the one shown, or None."""
        shown = self.current
        i = self.index + step
        while 0 <= i < len(self.places):
            place = self.places[i]
            if place != shown and (valid is None or valid(place)):
                return i
            i += step
        return None

    def can_back(self, valid=None):
        return self._target(-1, valid) is not None

    def can_forward(self, valid=None):
        return self._target(1, valid) is not None

    def back(self, valid=None):
        return self._move(-1, valid)

    def forward(self, valid=None):
        return self._move(1, valid)

    def _move(self, step, valid):
        i = self._target(step, valid)
        if i is None:
            return None
        self.index = i
        self._group = None       # the next pick starts a new step
        return self.places[i]
