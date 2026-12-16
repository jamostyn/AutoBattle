"""Card pictures for a window, fetched without making it wait.

One worker thread downloads pictures (`card_art.fetch_art`) one after another.
It never touches tkinter (not thread-safe) and never holds the loader or its
pictures; the window's own timer calls `collect()` and makes the images on the
main thread. A picture that could not be had is said once on stderr with its
reason, asked for again after RETRY_S (before: never until a restart, and
silently), and counted for a window's note (`unavailable_note`).
"""

import math
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
import urllib.error

from ..card_art import ART_DIR, CARD, cached, fetch_art, scale_fraction
from ..models import DataError

# Tallest a picture is drawn, by kind, in pixels; bigger ones are shrunk by a
# whole factor (tkinter's own subsample: no extra packages).
MAX_HEIGHT = {CARD: 300}
RETRY_S = 60   # a picture that failed is asked for again after this long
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


class ArtLoader:
    """image() gives a picture if it is ready and otherwise asks for it; a
    picture that failed (offline, missing, broken) is asked for again only after
    RETRY_S (or `retry_now`), so meanwhile the window shows the name and text.
    threaded=False fetches at once on the caller's thread (tests). clock and say
    (key, reason, detail) are swappable for tests."""

    def __init__(self, folder=ART_DIR, fetch=None, threaded=True, clock=time.monotonic, say=_say):
        self.folder = folder
        self.fetch = fetch
        self.threaded = threaded
        self.clock, self.say = clock, say
        self.images = {}     # (card id, kind) -> PhotoImage (kept, or Tk forgets it)
        self.failed = {}     # (card id, kind) -> (time, plain reason): asked for again after RETRY_S
        self.not_cards = set()   # keys that are no card id ("?"): there is nothing to fetch, ever
        self.pending = set()
        self._asks = queue.Queue()
        self._done = queue.Queue()
        self._worker = None

    def image(self, card_id, kind, master, height=None, crop=None):
        """height: draw it at most this tall (default MAX_HEIGHT of the kind); the same file can be
        drawn at two sizes. crop: (left, top, right, bottom) of the saved file: draw only that part
        (card_art.PORTRAIT), shrunk to height."""
        if crop is not None:
            part = (card_id, kind, height, crop)
            if part not in self.images:
                path = self._ready(card_id, kind, master)
                if path is None:
                    return None
                image = _cut(master, path, crop, height or MAX_HEIGHT[kind])
                if image is None:
                    self._failed((card_id, kind), UNREADABLE, "cut")
                    return None
                self.images[part] = image
            return self.images[part]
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
        if key in self.failed and self.clock() - self.failed[key][0] >= RETRY_S:
            del self.failed[key]   # long enough: ask again
        if key in self.images or key in self.failed or key in self.pending or key in self.not_cards:
            return self.images.get(key)
        try:
            path = cached(card_id, kind, self.folder)
        except DataError:  # not a card id (e.g. "?"): nothing to fetch
            self.not_cards.add(key)
            return None
        if path is not None:
            return self._load(key, path, master)
        self.pending.add(key)
        if self.threaded:
            self._start()
            self._asks.put(key)
        else:
            self._get(key)
            self.collect(master)
        return self.images.get(key)

    def _ready(self, card_id, kind, master):
        """The saved file's path once the whole picture is loaded (asking for it if need be), else None."""
        if self.image(card_id, kind, master) is None:
            return None
        return cached(card_id, kind, self.folder)

    def collect(self, master):
        """Make images for pictures the worker finished. True if any arrived
        (or failed), or a failed one is due to be asked for again, so the window
        knows to redraw (drawing asks for it)."""
        due = [key for key, (when, _) in self.failed.items() if self.clock() - when >= RETRY_S]
        for key in due:
            del self.failed[key]
        changed = bool(due)
        while True:
            try:
                key, path, problem = self._done.get_nowait()
            except queue.Empty:
                return changed
            changed = True
            self.pending.discard(key)
            if path is None:
                self._failed(key, failure_reason(problem) if problem else UNREADABLE, problem or "program error")
            else:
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
        if self._worker is not None:
            self._asks.put(None)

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
        if self._worker is None:
            # daemon: a download in progress never keeps the program open after closing.
            # The thread gets the queues, never the loader: the loader holds the pictures, and a
            # thread that freed them last would touch Tk off the window's thread (Tk fails then).
            self._worker = threading.Thread(target=_download_loop, name="card-art", daemon=True,
                                            args=(self._asks, self._done, self.folder, self.fetch))
            self._worker.start()

    def _get(self, key):
        self._done.put((key, *_download(key, self.folder, self.fetch)))


def _cut(master, path, box, height):
    """A new picture of the part ``box`` of the file at ``path``, scaled to (just under) ``height`` tall by
    whole zoom and shrink factors (card_art.scale_fraction; Tk's own copy: no extra packages). None if Tk
    can't read it."""
    left, top, right, bottom = box
    zoom, shrink = scale_fraction(bottom - top, height)
    try:
        whole = tk.PhotoImage(master=master, file=str(path))
        part = tk.PhotoImage(master=master)
        part.tk.call(part.name, "copy", whole.name, "-from", left, top, min(right, whole.width()),
                     min(bottom, whole.height()), "-zoom", zoom, zoom)
        if shrink > 1:
            small = tk.PhotoImage(master=master)
            small.tk.call(small.name, "copy", part.name, "-subsample", shrink, shrink)
            part = small
    except tk.TclError:
        return None
    return part


def _download_loop(asks, done, folder, fetch):
    """The download thread: one picture at a time until told to stop (None)."""
    while True:
        key = asks.get()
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
