"""Program start for every way of opening the app (``python3 -m autobattle``, ``run.py`` and the
packaged app): picks the window, the overlay, or one of the headless helpers by its flag."""

import sys


def run(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    flag, rest = (argv[0], argv[1:]) if argv else ("", [])
    if flag == "--self-test":        # headless: no window, for the build and the updater
        from . import selftest
        return selftest.run(rest)
    if flag == "--apply-update":     # the helper that swaps in a downloaded version
        from . import release_install
        return release_install.helper_main(argv[1:])
    if flag == "--import-card-data": # headless copy of the card data (also in the File menu)
        from . import card_data_import
        return card_data_import.main(rest)
    if flag == "--overlay":          # the small window over the game; optional Power.log path
        from .gui import overlay
        return overlay.main(rest)
    from .gui import app
    return app.main()
