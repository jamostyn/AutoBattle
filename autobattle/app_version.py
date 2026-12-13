"""Comparing version numbers like 0.1.6 (the app's own, a release's, what card data needs)."""

import re

from . import __version__


def parse_version(text):
    """'v0.2.0' or '0.2.0' -> (0, 2, 0). Raises ValueError for anything else."""
    found = re.fullmatch(r"v?([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})", str(text).strip())
    if not found:
        raise ValueError(f"not a version number: {text!r}")
    return tuple(int(part) for part in found.groups())


def is_newer(candidate, current=__version__):
    return parse_version(candidate) > parse_version(current)
