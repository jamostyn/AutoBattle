"""Shared test tools: quick minions and warbands, seeded battles, a hidden window, fake pop-ups."""

import atexit
import faulthandler
import gc
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from autobattle.combat import Battle
from autobattle.models import Warband, Minion, Slot

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# GitHub's test machines set CI=true.
IN_CI = os.environ.get("CI", "").lower() == "true"

SEEDS = range(20)  # enough coin flips to hit both "who goes first" and each target


def mk(name, attack, health, tier=1, keywords=(), effects=(), types=()):
    return Minion(name=name, tier=tier, attack=attack, health=health,
                  types=list(types), keywords=list(keywords), effects=list(effects))


def battle(side_a, side_b, seed=0, tier_a=1, tier_b=1, extra=(), keep_log=True, scripts=None, hand_a=()):
    """A Battle between two lists of minions. `extra` adds minions that are
    only summoned. hand_a: side A's hand, Slots of minions given in `extra`.
    Not run yet, so a test can inspect the boards afterwards."""
    minions = {m.name: m for m in [*side_a, *side_b, *extra]}
    warband_a = Warband("A", tier_a, [Slot(m.name) for m in side_a], hand=list(hand_a))
    warband_b = Warband("B", tier_b, [Slot(m.name) for m in side_b])
    return Battle(minions, warband_a, warband_b, rng=random.Random(seed), keep_log=keep_log,
                  scripts=scripts)


def like_the_real_overlay_opener(make):
    """A stand-in for the app's overlay opener that takes exactly the arguments the real one takes:
    a call the real opener would refuse (the 0.1.12 best_order_on mistake) fails here too.
    ``make(parent, **options)`` returns the stand-in overlay."""
    import inspect
    from autobattle.gui import overlay
    real = inspect.signature(overlay.open_overlay)

    def opener(*args, **options):
        real.bind(*args, **options)
        return make(*args, **options)
    return opener


def attack_lines(result):
    return [line for line in result.log if " attacks " in line]


class FreedOn:
    """Stands in for a Tk variable or picture: notes the thread that frees it. Tk objects must be
    freed on the window's thread; a background thread freeing one fails ("main thread is not in
    main loop") when no mainloop runs."""

    def __init__(self, threads):
        self.threads = threads

    def __del__(self):
        import threading
        self.threads.append(threading.current_thread())


class FakePrompts:
    """Stands in for pop-up questions: records errors, gives queued answers."""

    def __init__(self, texts=(), confirms=(), files=()):
        self.files = list(files)
        self.texts = list(texts)
        self.confirms = list(confirms)
        self.errors = []
        self.infos = []

    def error(self, text):
        self.errors.append(text)

    def info(self, text):
        self.infos.append(text)

    def confirm(self, text):
        return self.confirms.pop(0)

    def open_file(self, title):
        return self.files.pop(0)

    def text(self, title, prompt, initial=""):
        return self.texts.pop(0)


HANG_SECONDS = 120   # no window test takes this long; one that does has hung
_ROOT = None
_CAN_TK = None       # probe result, cached for the run
_SKIPPED = [0]       # window tests skipped this run


def _tk_works():
    """Probe once per run, in a separate process (a failed Tk start can kill
    the process outright): can a Tk window be created here?"""
    global _CAN_TK
    if _CAN_TK is None:
        if os.environ.get("SANDBOX_RUNTIME"):
            # Agent sandbox: Tk can't start, and a probe that tries makes macOS
            # pop up a "Python quit unexpectedly" window on the owner's screen.
            _CAN_TK = False
        else:
            code = "import tkinter; r = tkinter.Tk(); r.withdraw(); r.destroy()"
            try:
                _CAN_TK = subprocess.run([sys.executable, "-c", code], capture_output=True,
                                         timeout=30).returncode == 0
            except (OSError, subprocess.SubprocessError):
                _CAN_TK = False
        if not _CAN_TK:
            atexit.register(_say_skipped)
    return _CAN_TK


def _say_skipped():
    print(f"NOTICE: Tk window cannot start here; {_SKIPPED[0]} window tests skipped "
          "(needs window). If this is the owner's Mac, Tk is broken.", file=sys.stderr)


def find_button(widget, text):
    """The button labelled `text` anywhere inside `widget` (tests need not know how a window is laid out)."""
    found = [child for child in _descendants(widget) if child.winfo_class() == "TButton" and child.cget("text") == text]
    if len(found) != 1:
        raise LookupError(f"{len(found)} buttons labelled {text!r}")
    return found[0]


def _descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from _descendants(child)


def hidden_root():
    """One never-shown window shared by every window test (made once per run).
    Skips the test ("needs window") when no Tk window can be created."""
    global _ROOT
    if not _tk_works():
        _SKIPPED[0] += 1
        raise unittest.SkipTest("needs window")
    # Window objects left over from earlier tests are freed here, on this thread, not by a
    # background thread that happens to trigger garbage collection (Tk fails there: "main thread
    # is not in main loop"; Tcl aborted the whole program on Windows with Python 3.12).
    gc.collect()
    if _ROOT is None:
        import tkinter as tk
        _ROOT = tk.Tk()
        _ROOT.withdraw()
        atexit.register(faulthandler.cancel_dump_traceback_later)
    # A window test that hangs would otherwise run until the CI job's time limit and name nothing:
    # re-armed at the start of every window test, this stops the run with the stack of the hang.
    faulthandler.dump_traceback_later(HANG_SECONDS, exit=True)
    return _ROOT


def make_real(widget):
    """Give a never-shown widget its system window now. Tk makes one only when a widget is first
    shown (Tk 9 on macOS), and Tk drops the events it sends itself (<<NotebookTabChanged>>,
    <<TreeviewSelect>>) to a widget without one; the hidden test window is never shown."""
    widget.winfo_id()
    return widget


def wait_until(widget, done, seconds=20):
    """Let the window run (its background-work checks fire every 100 ms) until done() is true.
    Returns done(). A fixed count of update() calls is not enough: on a fast machine they all run
    before the background work finishes."""
    import time
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        widget.update()
        time.sleep(0.01)
    return done()


class TempFolderCase(unittest.TestCase):
    """Gives each test its own empty folder at ``self.tmp`` (inside the project's git-ignored
    .scratch folder, which is made if missing)."""

    def setUp(self):
        base = PROJECT_ROOT / ".scratch" / "tests"
        base.mkdir(parents=True, exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(prefix="ab-test-", dir=base))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)


def temp_folder():
    """A context manager: an empty folder (a str path) inside the project's git-ignored .scratch, removed after."""
    import contextlib

    @contextlib.contextmanager
    def made():
        base = PROJECT_ROOT / ".scratch" / "tests"
        base.mkdir(parents=True, exist_ok=True)
        folder = tempfile.mkdtemp(prefix="ab-test-", dir=base)
        try:
            yield folder
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    return made()


def png(width, height):
    """A whole, plain grey PNG made by hand (no network, no picture files in the repo)."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\x00" + b"\x80" * width for _ in range(height))  # filter 0, grey pixels
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
