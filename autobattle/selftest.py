"""``--self-test``: a headless check that a built app is whole. No window is opened.

Used by the release workflow on every build and by the updater before and after it swaps in a
new version (``release_install.self_test``). Exit code 0 = passed. With a file name, the
result is also written there (a windowed Windows program has no console to print to).
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import __version__
from .compat import IS_MAC, resource_path, tls_context


def checks() -> list[str]:
    """Run every check. -> what is wrong (empty when all pass)."""
    problems: list[str] = []

    def attempt(name, work):
        try:
            work()
        except Exception as exc:  # any failure is a finding, not a crash
            problems.append(f"{name}: {type(exc).__name__}: {exc}")

    def window_code():
        import tkinter  # noqa: F401  (the toolkit is bundled; a window is not created)
        from . import card_data_import, release_install, release_update  # noqa: F401
        from .gui import app, overlay  # noqa: F401

    def simulator():
        from .models import Minion, Slot, Warband
        from .simulate import run_many
        big = Minion(name="Big", tier=1, attack=3, health=3)
        small = Minion(name="Small", tier=1, attack=1, health=1)
        stats = run_many({m.name: m for m in (big, small)}, Warband("A", 1, [Slot("Big")]),
                         Warband("B", 1, [Slot("Small")]), runs=20, seed=1)
        if stats.wins_a != 20:
            raise RuntimeError(f"the bigger minion won {stats.wins_a} of 20 fights")

    def effect_examples():
        from .custom import EXAMPLES_DIR, load_scripts
        if len(load_scripts((EXAMPLES_DIR,))) < 2:
            raise RuntimeError("the example effect files are missing")

    def assets():
        for name in ("app.png", "app.ico"):
            if not (resource_path("assets") / name).is_file():
                raise FileNotFoundError(name)

    def secure_connections():
        # Offline: only counts the certificates every download uses. A Mac app with none can't fetch anything.
        if IS_MAC and not tls_context().cert_store_stats()["x509_ca"]:
            raise RuntimeError("no CA certificates loaded")

    attempt("program code", window_code)
    attempt("fights", simulator)
    attempt("example effects", effect_examples)
    attempt("bundled files", assets)
    attempt("secure connections", secure_connections)
    return problems


def run(argv: list[str] | None = None) -> int:
    problems = checks()
    text = (f"self-test OK, version {__version__}" if not problems
            else "self-test FAILED\n" + "\n".join(problems))
    if argv:
        try:
            Path(argv[0]).write_text(text + "\n", encoding="utf-8")
        except OSError:
            pass
    stream = sys.stdout if not problems else sys.stderr
    if stream:   # None in a windowed Windows build
        print(text, file=stream)
    return 1 if problems else 0
