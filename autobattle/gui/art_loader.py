"""Card pictures for a window, fetched without making it wait.

Worker threads (one by default; the overlay uses several) download pictures (`card_art.fetch_art`).
It never touches tkinter (not thread-safe) and never holds the loader or its
pictures; the window's own timer calls `collect()` and makes the images on the
main thread. A picture that could not be had is said once on stderr with its
reason, asked for again after RETRY_S (before: never until a restart, and
silently), and counted for a window's note (`unavailable_note`).
"""

import collections
import math
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
import urllib.error

from ..card_art import ART_DIR, CARD, CARD_BOUNDS, cached, fetch_art
from ..models import DataError

# Tallest a picture is drawn, by kind, in pixels; bigger ones are shrunk by a
# whole factor (tkinter's own subsample: no extra packages).
MAX_HEIGHT = {CARD: 300}
RETRY_S = 60   # a picture that failed is asked for again after this long
SCALED_KEEP = 400   # scaled pictures kept at once (the Minions page draws a few dozen); the oldest are forgotten
# Why a picture is missing, in plain words (the replay window's note).
OFFLINE = "couldn't reach the picture site"
NOT_THERE = "the picture site doesn't have it"
UNREADABLE = "the picture couldn't be read"


def failure_reason(problem):
    """Plain reason for a DataError from card_art.fetch_art (the network error is its cause)."""
    cause = problem.__cause__
    if isinstance(cause, urllib.error.HTTPError):
        return NOT_THERE
    if isinstance(cause, OSError):   # offline, a timeout, a certificate problem
        return OFFLINE
    return UNREADABLE


def unavailable_note(failures):
    """The replay window's line: "" when every picture asked for arrived.
    failures: {(card id, kind): (time, reason)} (ArtLoader.failed)."""
    count = len({card_id for card_id, _ in failures})
    if not count:
        return ""
    head = "1 minion has no picture" if count == 1 else f"{count} minions have no picture"
    why = OFFLINE if {reason for _, reason in failures.values()} == {OFFLINE} else "couldn't load them"
    return f"{head} ({why}). Trying again every minute."


def _say(key, reason, detail):
    print(f"Card picture {key[0]}: {reason} ({detail})", file=sys.stderr)


class _Asks:
    """The pictures waiting to be downloaded: the NEWEST ask goes first (what is on screen now, not what was
    scrolled past), and `keep_only` drops asks nobody is waiting for any more."""

    def __init__(self):
        self._waiting = []
        self._more = threading.Condition()

    def put(self, key):
        """Ask for `key`; one already waiting moves to the front (asked again: it is wanted now)."""
        with self._more:
            if key in self._waiting:
                self._waiting.remove(key)
            self._waiting.append(key)
            self._more.notify()

    def stop(self):
        with self._more:
            self._waiting.append(None)
            self._more.notify()

    def take(self):
        """The newest ask (None: stop). Waits while there is none."""
        with self._more:
            while not self._waiting:
                self._more.wait()
            return self._waiting.pop()

    def keep_only(self, keys):
        """Drop every waiting ask not in `keys`; -> the dropped ones."""
        with self._more:
            dropped = [k for k in self._waiting if k is not None and k not in keys]
            self._waiting = [k for k in self._waiting if k is None or k in keys]
            return dropped


class ArtLoader:
    """image() gives a picture if it is ready and otherwise asks for it; a
    picture that failed (offline, missing, broken) is asked for again only after
    RETRY_S (or `retry_now`), so meanwhile the window shows the name and text.
    threaded=False fetches at once on the caller's thread (tests). clock and say
    (key, reason, detail) are swappable for tests."""

    def __init__(self, folder=ART_DIR, fetch=None, threaded=True, clock=time.monotonic, say=_say, workers=1):
        """workers: download threads (the overlay asks for a whole warband at once: several at a time)."""
        self.folder = folder
        self.workers = max(1, workers)
        self.fetch = fetch
        self.threaded = threaded
        self.clock, self.say = clock, say
        self.images = {}     # (card id, kind) -> PhotoImage (kept, or Tk forgets it)
        self.scaled = collections.OrderedDict()   # (card id, kind, "scale", (zoom, shrink)) -> PhotoImage, newest last
        self.arrived = set()   # keys whose picture arrived (or failed) since the last `take_arrived`
        self._wants_full = set()   # keys asked for at their own size (their arrival is loaded at once)
        self.failed = {}     # (card id, kind) -> (time, plain reason): asked for again after RETRY_S
        self.not_cards = set()   # keys that are no card id ("?"): there is nothing to fetch, ever
        self.pending = set()
        self._asks = _Asks()
        self._done = queue.Queue()
        self._threads = []

    def want(self, card_id, kind):
        """Make sure the picture will be on disk soon, without drawing it (no window needed): True if it is
        saved already, else it is asked for (as image() would) and False."""
        if (card_id, kind) in self.images:
            return True
        return self._saved_or_ask((card_id, kind), None) is not None

    def image(self, card_id, kind, master, height=None, scale=None):
        """height: draw it at most this tall (default MAX_HEIGHT of the kind); the same file can be
        drawn at two sizes. scale: (zoom, shrink): the whole card (card_art.CARD_BOUNDS: the picture
        without its see-through margin) scaled by zoom / shrink (card_art.scale_fraction; the Minions tab):
        the file is read once, straight to that size (no full-size copy is made or kept)."""
        if scale is not None:
            sized = (card_id, kind, "scale", tuple(scale))
            if sized in self.scaled:
                self.scaled.move_to_end(sized)
                return self.scaled[sized]
            path = self._saved_or_ask((card_id, kind), master)
            if path is None:
                return None
            image = _scaled(master, path, *scale)
            if image is None:
                self._failed((card_id, kind), UNREADABLE, "scale")
                return None
            self.scaled[sized] = image
            while len(self.scaled) > SCALED_KEEP:
                self.scaled.popitem(last=False)
            return image
        if height is not None:
            small = (card_id, kind, height)
            if small not in self.images:
                full = self.image(card_id, kind, master)
                if full is None:
                    return None
                factor = math.ceil(full.height() / height)
                self.images[small] = full.subsample(factor) if factor > 1 else full
            return self.images[small]
        key = (card_id, kind)
        self._wants_full.add(key)
        if key in self.images:
            return self.images[key]
        path = self._saved_or_ask(key, master)
        if path is not None:
            return self._load(key, path, master)
        return self.images.get(key)

    def _saved_or_ask(self, key, master):
        """The saved file's path for ``key``, or None after asking for it (a worker downloads it; a failed one
        is asked for again only after RETRY_S)."""
        if key in self.failed and self.clock() - self.failed[key][0] >= RETRY_S:
            del self.failed[key]   # long enough: ask again
        if key in self.pending and self.threaded:
            self._asks.put(key)   # still waiting: it is wanted now, so it goes to the front
            return None
        if key in self.failed or key in self.pending or key in self.not_cards:
            return None
        try:
            path = cached(key[0], key[1], self.folder)
        except DataError:  # not a card id (e.g. "?"): nothing to fetch
            self.not_cards.add(key)
            return None
        if path is not None:
            return path
        self.pending.add(key)
        if self.threaded:
            self._start()
            self._asks.put(key)
            return None
        self._get(key)
        self.collect(master)
        return cached(key[0], key[1], self.folder) if key not in self.failed else None

    def only_wanted(self, keys):
        """Stop asking for pictures nobody is waiting for: the downloads not yet started whose key is not in
        ``keys`` (what the window draws now) are dropped, and may be asked for again later."""
        dropped = self._asks.keep_only(set(keys))
        self.pending.difference_update(dropped)
        return len(dropped)

    def drop_scaled(self, keep):
        """Forget scaled pictures whose (zoom, shrink) is not ``keep`` (the size just left: they would only
        take memory)."""
        for sized in [k for k in self.scaled if k[3] != tuple(keep)]:
            del self.scaled[sized]

    def collect(self, master):
        """Make images for pictures the worker finished. True if any arrived
        (or failed), or a failed one is due to be asked for again, so the window
        knows to redraw (drawing asks for it)."""
        due = [key for key, (when, _) in self.failed.items() if self.clock() - when >= RETRY_S]
        for key in due:
            del self.failed[key]
        self.arrived.update(due)
        changed = bool(due)
        while True:
            try:
                key, path, problem = self._done.get_nowait()
            except queue.Empty:
                return changed
            changed = True
            self.pending.discard(key)
            self.arrived.add(key)
            if path is None:
                self._failed(key, failure_reason(problem) if problem else UNREADABLE, problem or "program error")
            elif key in self._wants_full:   # a scaled picture is made when it is drawn, from the saved file
                self._load(key, path, master)

    def retry_now(self):
        """Forget every failure, so the next image() asks again at once. -> how many were forgotten."""
        count = len(self.failed)
        self.failed.clear()
        return count

    def _failed(self, key, reason, detail):
        self.failed[key] = (self.clock(), reason)
        self.say(key, reason, detail)

    def stop(self):
        for _ in self._threads:
            self._asks.stop()

    def _load(self, key, path, master):
        try:
            image = tk.PhotoImage(master=master, file=str(path))
        except tk.TclError as problem:  # a file tkinter can't read: show the name instead
            self._failed(key, UNREADABLE, problem)
            return None
        factor = math.ceil(image.height() / MAX_HEIGHT[key[1]])
        if factor > 1:
            image = image.subsample(factor)
        self.images[key] = image
        return image

    def _start(self):
        while len(self._threads) < self.workers:
            # daemon: a download in progress never keeps the program open after closing.
            # The thread gets the queues, never the loader: the loader holds the pictures, and a
            # thread that freed them last would touch Tk off the window's thread (Tk fails then).
            worker = threading.Thread(target=_download_loop, name="card-art", daemon=True,
                                      args=(self._asks, self._done, self.folder, self.fetch))
            worker.start()
            self._threads.append(worker)

    def _get(self, key):
        self._done.put((key, *_download(key, self.folder, self.fetch)))


def _scaled(master, path, zoom, shrink):
    """A new picture of the card in the file at ``path`` (CARD_BOUNDS) scaled by zoom / shrink (whole
    factors; Tk's own copy and subsample: no extra packages). None if Tk can't read it."""
    left, top, right, bottom = CARD_BOUNDS
    try:
        whole = tk.PhotoImage(master=master, file=str(path))
        image = tk.PhotoImage(master=master)
        # zoom and subsample in ONE pass (Tk makes only the finished size, never a zoomed-up copy first)
        image.tk.call(image.name, "copy", whole.name, "-from", left, top, min(right, whole.width()),
                      min(bottom, whole.height()), "-zoom", zoom, zoom, "-subsample", shrink, shrink)
        del whole
    except tk.TclError:
        return None
    return image


def _download_loop(asks, done, folder, fetch):
    """The download thread: one picture at a time until told to stop (None)."""
    while True:
        key = asks.take()
        if key is None:
            return
        done.put((key, *_download(key, folder, fetch)))


def _download(key, folder, fetch):
    """(the saved picture's path, None) or (None, the DataError; None for a program error)."""
    options = {} if fetch is None else {"fetch": fetch}
    try:
        return fetch_art(*key, folder=folder, **options), None
    except DataError as problem:
        return None, problem
    except Exception:  # a bug: report it, but keep fetching the other pictures
        traceback.print_exc()
        return None, None
