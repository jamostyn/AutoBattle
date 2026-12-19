"""Tests never touch the owner's saved logs: point the one logs-folder setting at a
git-ignored scratch folder before autobattle.log_archive is imported."""

import os
import unittest
from pathlib import Path

_SCRATCH = Path(__file__).resolve().parent.parent / ".scratch"
os.environ.setdefault("AUTOBATTLE_LOGS_DIR", str(_SCRATCH / "test-logs"))

# A test or class whose set-up or run takes over 2 s is marked @slow: it runs in the full suite and
# on GitHub, and is skipped when AUTOBATTLE_SKIP_SLOW is set (the affected tier:
# `python3 tools/affected_tests.py` prints the command with it). A marked class skips its set-up too.
slow = unittest.skipIf(bool(os.environ.get("AUTOBATTLE_SKIP_SLOW")), "slow: skipped in affected runs")


def load_tests(loader, standard_tests, pattern):
    """Load every test file here, plus the private ones in data/tests/ when that
    folder exists (it never ships), so the full run cannot skip them."""
    here = Path(__file__).resolve().parent
    for path in sorted(here.glob(pattern or "test*.py")):
        standard_tests.addTests(loader.loadTestsFromName(f"{__name__}.{path.stem}"))
    for path in sorted((here / "dev_only").glob(pattern or "test*.py")):   # dev-only logic; never shipped
        standard_tests.addTests(loader.loadTestsFromName(f"{__name__}.dev_only.{path.stem}"))
    private = here.parent / "data" / "tests"
    if private.is_dir():
        standard_tests.addTests(loader.discover(str(private), pattern or "test*.py", top_level_dir=str(private)))
    return standard_tests
