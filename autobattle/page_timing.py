"""How fast the Minions page really is, written as plain lines to a small file in the user data folder
(`minion-page-timing.log`, next to the settings), so a person's own computer can say whether it feels slow:
no window code here, and nothing leaves the computer. The overlay's best-order pictures get one line per
answer in `overlay-timing.log` (OrderPictureTimer).

One line each time the page is opened or its size changes ("first screenful") and one every SCROLL_EVERY
scroll redraws. The numbers are milliseconds measured around the work the window's own thread does.
"""

import time
from datetime import datetime

from . import paths

FILE_NAME = "minion-page-timing.log"
OVERLAY_FILE = "overlay-timing.log"
GIVE_UP_S = 30              # a best-order picture still missing this long after the order showed is reported as such
SCROLL_EVERY = 100          # scroll redraws between two lines
KEEP_BYTES = 60_000         # the file is started again when it is longer than this


def write_to_file(line, name=FILE_NAME):
    """Append one line to the log file `name` (never raises: a log that can't be written is skipped)."""
    try:
        path = paths.state_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > KEEP_BYTES:
            path.unlink()
        with open(path, "a", encoding="utf-8") as file:
            file.write(line + "\n")
    except OSError:
        pass


class PageTimer:
    """Collects timings; `write(line)` receives each finished line (tests pass a list's append)."""

    def __init__(self, write=write_to_file, clock=time.perf_counter, now=datetime.now):
        self.write, self.clock, self.now = write, clock, now
        self._started = None
        self._reset()

    def _reset(self):
        self.scrolls, self.scroll_total, self.scroll_worst = 0, 0.0, 0.0
        self.pictures, self.picture_total, self.picture_worst = 0, 0.0, 0.0
        self.dropped, self.waits = 0, []

    # --- what the page reports ------------------------------------------------------
    def begin(self):
        """The page starts building (opened, a new list, a new size)."""
        self._started = self.clock()

    def finished_first_screen(self, what, tiles):
        """The first screenful is drawn: one line. `what`: "opened" or "size <name>"."""
        if self._started is None:
            return
        ms = (self.clock() - self._started) * 1000
        self._started = None
        self._say(f"{what}: first screenful {ms:.0f} ms, {tiles} tiles; {self._pictures_text()}")
        self._reset()

    def scrolled(self, seconds):
        self.scrolls += 1
        self.scroll_total += seconds * 1000
        self.scroll_worst = max(self.scroll_worst, seconds * 1000)
        if self.scrolls >= SCROLL_EVERY:
            self.flush()

    def picture_made(self, seconds):
        self.pictures += 1
        self.picture_total += seconds * 1000
        self.picture_worst = max(self.picture_worst, seconds * 1000)

    def picture_waited(self, seconds):
        self.waits.append(seconds)

    def asks_dropped(self, count):
        self.dropped += count

    def flush(self):
        """Write what has been collected since the last line (if anything)."""
        if self.scrolls or self.pictures or self.waits:
            self._say(f"scrolling: {self.scrolls} redraws, average {self.scroll_total / max(1, self.scrolls):.1f} ms, "
                      f"longest {self.scroll_worst:.0f} ms; {self._pictures_text()}")
        self._reset()

    def _pictures_text(self):
        text = f"{self.pictures} pictures made"
        if self.pictures:
            text += f" (average {self.picture_total / self.pictures:.1f} ms, longest {self.picture_worst:.0f} ms)"
        if self.waits:
            text += f", longest wait for a picture on screen {max(self.waits):.1f} s"
        return text + f", {self.dropped} downloads dropped (scrolled past)"

    def _say(self, text):
        self.write(f"{self.now():%Y-%m-%d %H:%M:%S} minions page: {text}")


class OrderPictureTimer:
    """One line per best order the overlay shows: how many of its pictures were there the moment it showed and,
    if not all, how long until the last one arrived (or how many were still missing after GIVE_UP_S)."""

    def __init__(self, write=lambda line: write_to_file(line, OVERLAY_FILE), clock=time.perf_counter, now=datetime.now):
        self.write, self.clock, self.now = write, clock, now
        self._key, self._started, self._at_once, self._done = None, 0.0, 0, True

    def shown(self, key, total, ready):
        """The order `key` is drawn with `ready` of its `total` pictures (called at every redraw)."""
        if key != self._key:
            self._key, self._started, self._at_once, self._done = key, self.clock(), ready, False
        if self._done:
            return
        waited = self.clock() - self._started
        head = f"best order: {total} pictures, {self._at_once} ready when it showed"
        if ready >= total:
            self._say(head if self._at_once >= total else f"{head}, the last arrived after {waited * 1000:.0f} ms")
        elif waited >= GIVE_UP_S:
            self._say(f"{head}, {total - ready} still missing after {GIVE_UP_S} s")

    def _say(self, text):
        self._done = True
        self.write(f"{self.now():%Y-%m-%d %H:%M:%S} overlay: {text}")
