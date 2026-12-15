"""The program PyInstaller packages: the same start as ``python3 -m autobattle``."""

import sys

from autobattle.entry import run

if __name__ == "__main__":
    sys.exit(run())
