"""Program start for every way of opening the app (``python3 -m autobattle``, ``run.py`` and the
packaged app): picks the window or one of the headless helpers by its flag."""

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
    if flag == "--check-card-data":  # headless: does a card-data folder load? (before a version is used or published)
        from . import card_data_check
        return card_data_check.main(rest)
    if flag in ("--order-battles", "--check-helpers"):  # a best-order search's helper; the builds' check of helpers
        from . import order_crew
        return order_crew.helper_main() if flag == order_crew.HELPER_FLAG else order_crew.check_main(rest)
    if flag == "--dev":            # the window with the experimental features (gui/dev_only)
        from .gui import app
        return app.main(dev=True)
    from .gui import app
    return app.main()
