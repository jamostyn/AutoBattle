"""Where published card data comes from: the ONE place for its names. No network, no window.

The three names are public (an app's Client ID is not a secret). While one is empty, or no public key for
checking card data is in the app yet (``signature.PUBLIC_KEYS``), the feature shows nowhere.
"""

from . import paths, signature

CLIENT_ID = ""     # the GitHub App's "Client ID" (not its App ID, never a client secret)
OWNER = ""         # the organization that owns the private repository
REPOSITORY = "card-data"    # the private repository's name; renaming it on GitHub stops updates (redirects are refused)


def set_up():
    """Whether this copy of the app can offer card-data updates."""
    return bool(CLIENT_ID and OWNER and REPOSITORY and signature.PUBLIC_KEYS) and paths.may_sync()
