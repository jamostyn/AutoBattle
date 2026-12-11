"""Where the app's private card data lives: ONE setting, ``CARD_DATA_DIR``.

Card data (the card file, effect catalog and scripts, card pictures, shop rules, the saved
library) is private and never part of a release. Order: env ``AUTOBATTLE_CARD_DATA_DIR``; run
from source: the project's own ``data/`` folder (as always); packaged app: ``card_data`` next to
the saved logs, in the user data folder (``data_folder.logs_dir().parent``). Updates never touch
it. ``card_data_import`` puts files there; ``state_path`` is for the updater's own small files.
"""

import os
from pathlib import Path

from . import compat
from .data_folder import default_data_folder, logs_dir

CARD_DATA_ENV = "AUTOBATTLE_CARD_DATA_DIR"
PROJECT_DATA = Path(__file__).resolve().parent.parent / "data"


def card_data_dir():
    if os.environ.get(CARD_DATA_ENV):
        return Path(os.environ[CARD_DATA_ENV])
    return logs_dir().parent / "card_data" if compat.IS_FROZEN else PROJECT_DATA


CARD_DATA_DIR = card_data_dir()

# What the app needs to be useful, as (path under CARD_DATA_DIR, what it holds).
REQUIRED = (("cards/cards.json", "the card file"),
            ("effects/card_effects.json", "the card effects"),
            ("tavern_rules.json", "the shop rules"))
MISSING_HELP = ("Choose File > Import card data from a folder... and pick the folder that holds "
                "cards, effects and card_art.")


def missing(folder=None):
    """What is absent from the card-data folder: names like 'the card file'."""
    folder = Path(folder or CARD_DATA_DIR)
    return [what for name, what in REQUIRED if not (folder / name).is_file()]


def missing_text(folder=None):
    """One plain sentence about missing card data, or None when it is all there."""
    absent = missing(folder)
    if not absent:
        return None
    return f"Card data is missing ({', '.join(absent)}). {MISSING_HELP}"


def state_path(name):
    """A file or folder of the app's own (update notes, staging): in the user data folder,
    under ``app-state``; never in the card data. Its parent is made."""
    folder = default_data_folder() / "app-state"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return folder / name
