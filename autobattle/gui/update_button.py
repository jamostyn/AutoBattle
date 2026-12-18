"""The 'Check for updates' button (the work is in the backend: updates.py or release_update.py)."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import ttk

from ..updates import UpdateError
from .copyable import show_message

CHECK, RESTART = "Check for updates", "Restart and update"
POLL_MS = 200   # how often to look whether the background work is done; feels immediate
MAX_LINES = 10  # what's new: more would not fit in a message box


class UpdateButton(ttk.Button):
    """``backend``: ``updates.current()``. ``restart``: called once the new files are in place.
    ``busy_changed(label or None)``: told when work starts (with its label) and ends (the Help menu entry follows it)."""

    def __init__(self, master, restart, backend, busy_changed=None):
        super().__init__(master, text=CHECK, command=self.clicked)
        self._restart = restart
        self._backend = backend
        self._busy_changed = busy_changed or (lambda label: None)
        self._news: list[str] = []

    def auto_check(self) -> None:
        """At start-up: look quietly (at most once a day, if the backend does that) and offer
        only when there is something new. No news, or any problem, shows nothing."""
        if getattr(self._backend, "AUTOMATIC", False) and self._backend.due() \
                and not self.instate(["disabled"]):
            self._in_background("Checking…", self._backend.check,
                                lambda news: self._checked(news, quiet=True), quiet=True)

    def clicked(self) -> None:
        if self._news:
            self._offer()
        elif not self.instate(["disabled"]):  # the Help menu can ask while it's busy
            self._in_background("Checking…", self._backend.check, self._checked)

    def _checked(self, news: list[str], quiet: bool = False) -> None:
        self._news = news
        if news:
            self.configure(text=RESTART)
            self._offer()
        elif not quiet:
            show_message(self, CHECK, "You have the newest version.")

    def _offer(self) -> None:
        if self.instate(["disabled"]):
            return
        lines = [f"•  {line}" for line in self._news[:MAX_LINES]]
        if len(self._news) > MAX_LINES:
            lines.append(f"…and {len(self._news) - MAX_LINES} more")
        if show_message(self, "Update found", "What's new:\n\n" + "\n".join(lines)
                        + "\n\nRestart now and apply the update?", buttons=("Yes", "No")) == "Yes":
            self._in_background("Updating…", self._backend.apply, lambda _: self._restart())

    def _in_background(self, label: str, work, done, quiet: bool = False) -> None:
        """Run work() without freezing the window, then done(its result). ``quiet``: a problem
        is not shown."""
        self.configure(text=label, state="disabled")
        self._busy_changed(label)
        outcome: queue.Queue = queue.Queue()

        def job():
            try:
                outcome.put((work(), None))
            except Exception as exc:  # shown to the user below
                outcome.put((None, exc))

        def look():
            # A form opened meanwhile holds the grab: a restart would lose what's typed in it.
            if outcome.empty() or form_open(self):
                self.after(POLL_MS, look)
                return
            result, error = outcome.get()
            self._news = []  # after a failed update, look again: it may have been fixed since
            self.configure(text=CHECK, state="normal")
            self._busy_changed(None)
            if error:
                if not quiet:
                    show_message(self, CHECK, str(error) if isinstance(error, UpdateError)
                                 else "Something went wrong, and nothing was changed. Try again later.\n\n"
                                      f"Details: {type(error).__name__}: {error}")
            else:
                done(result)

        threading.Thread(target=job, daemon=True).start()
        self.after(POLL_MS, look)


def form_open(widget) -> bool:
    """True while a window the person can see holds the grab (a form or question being answered). A grab
    left on a window nobody can see (hidden, or already gone) never holds the work back: the person cannot
    close what they cannot see, so "Updating…" would wait forever."""
    for name in widget.tk.splitlist(widget.tk.call("grab", "current")):
        try:
            if widget.tk.getboolean(widget.tk.call("winfo", "viewable", name)):
                return True
        except tk.TclError:   # the window is gone
            continue
    return False
