"""Which updater this copy uses. A packaged app follows GitHub Releases (``release_update.py``);
a copy run from source has nothing to follow and shows no update button."""

from __future__ import annotations

from .compat import IS_FROZEN


class UpdateError(Exception):
    """Updating isn't possible; the message says why and what to do."""


def current():
    """The updater module for this copy, or None (running from source)."""
    if IS_FROZEN:
        from . import release_update
        return release_update
    return None
