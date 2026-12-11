"""Card pictures for a window, fetched without making it wait.

The one place in the program that starts a thread: one worker that downloads
pictures (`card_art.fetch_art`) one after another. It never touches tkinter
(not thread-safe); the window's own timer calls `collect()` and makes the
images on the main thread.
"""

import math
import queue
import threading
import tkinter as tk
import traceback

from ..card_art import ART_DIR, CARD, cached, fetch_art
from ..models import DataError

# Tallest a picture is drawn, by kind, in pixels; bigger ones are shrunk by a
# whole factor (tkinter's own subsample: no extra packages).
MAX_HEIGHT = {CARD: 300}


class ArtLoader:
    """image() gives a picture if it is ready and otherwise asks for it; a
    picture that failed (offline, missing, broken) is not asked for again
    this run, so the window shows the name and text instead.
    threaded=False fetches at once on the caller's thread (tests)."""

    def __init__(self, folder=ART_DIR, fetch=None, threaded=True):
        self.folder = folder
        self.fetch = fetch
        self.threaded = threaded
        self.images = {}     # (card id, kind) -> PhotoImage (kept, or Tk forgets it)
        self.failed = set()  # (card id, kind)
        self.pending = set()
        self._asks = queue.Queue()
        self._done = queue.Queue()
        self._worker = None

    def image(self, card_id, kind, master, height=None):
        """height: draw it at most this tall (default MAX_HEIGHT of the kind);
        the same file can be drawn at two sizes."""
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
        if key in self.images or key in self.failed or key in self.pending:
            return self.images.get(key)
        try:
            path = cached(card_id, kind, self.folder)
        except DataError:  # not a card id (e.g. "?"): nothing to fetch
            self.failed.add(key)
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

    def collect(self, master):
        """Make images for pictures the worker finished. True if any arrived
        (or failed), so the window knows to redraw."""
        changed = False
        while True:
            try:
                key, path = self._done.get_nowait()
            except queue.Empty:
                return changed
            changed = True
            self.pending.discard(key)
            if path is None:
                self.failed.add(key)
            else:
                self._load(key, path, master)

    def stop(self):
        if self._worker is not None:
            self._asks.put(None)

    def _load(self, key, path, master):
        try:
            image = tk.PhotoImage(master=master, file=str(path))
        except tk.TclError:  # a file tkinter can't read: show the name instead
            self.failed.add(key)
            return None
        factor = math.ceil(image.height() / MAX_HEIGHT[key[1]])
        if factor > 1:
            image = image.subsample(factor)
        self.images[key] = image
        return image

    def _start(self):
        if self._worker is None:
            # daemon: a download in progress never keeps the program open after closing.
            self._worker = threading.Thread(target=self._work, name="card-art", daemon=True)
            self._worker.start()

    def _work(self):
        while True:
            key = self._asks.get()
            if key is None:
                return
            self._get(key)

    def _get(self, key):
        options = {} if self.fetch is None else {"fetch": self.fetch}
        try:
            path = fetch_art(*key, folder=self.folder, **options)
        except DataError:
            path = None
        except Exception:  # a bug: report it, but keep fetching the other pictures
            traceback.print_exc()
            path = None
        self._done.put((key, path))
