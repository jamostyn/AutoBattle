"""Where the app's private card data lives: ONE setting, ``CARD_DATA_DIR``.

Card data (the card file, effect catalog and scripts, card pictures, shop rules, the saved
library) is private and never part of a release. Order: env ``AUTOBATTLE_CARD_DATA_DIR``; run
from source: the project's own ``data/`` folder (as always); packaged app: ``card_data`` next to
the saved logs, in the user data folder (``data_folder.logs_dir().parent``). Updates never touch
it. ``card_data_import`` puts files there; ``state_path`` is for the updater's own small files.

An installed app may also have a synced version of the card data (``card_data_versions.py``, in the OS user
folder of this computer). When there is a good one it is used, whole, for the files in
``card_data_files.FILES``; ``card_data_file`` is the one place that decides. Pictures, card files of other game
builds, effect scripts and the saved library always come from ``CARD_DATA_DIR``. The choice is made once, when
this module is loaded, so one run never mixes two versions; a new version is used from the next start.
"""

import os
from pathlib import Path

from . import card_data_versions, compat
from .card_data_files import FILES
from .data_folder import default_data_folder, logs_dir

CARD_DATA_ENV = "AUTOBATTLE_CARD_DATA_DIR"
PROJECT_DATA = Path(__file__).resolve().parent.parent / "data"


def card_data_dir():
    if os.environ.get(CARD_DATA_ENV):
        return Path(os.environ[CARD_DATA_ENV])
    return logs_dir().parent / "card_data" if compat.IS_FROZEN else PROJECT_DATA


CARD_DATA_DIR = card_data_dir()


def synced_versions():
    """Where this computer keeps synced card data: never in the chosen data folder, which may itself be a
    folder that a cloud service copies about."""
    return card_data_versions.Versions(compat.user_data_folder() / "card-data-versions")


def may_sync():
    """Whether this copy uses synced card data at all. Never a source copy (its data/ folder is where the card
    data is made), nor one whose environment names the folder."""
    return compat.IS_FROZEN and not os.environ.get(CARD_DATA_ENV)


def _synced():
    """(number, folder) of the synced version this run uses, or None."""
    return synced_versions().in_use() if may_sync() else None


SYNCED = _synced()


def synced_loaded(worked):
    """Told at start whether the synced version in use really loaded: see ``Versions.loaded``."""
    if SYNCED:
        synced_versions().loaded(SYNCED[0], worked)


def card_data_file(place):
    """Where the app reads one of ``card_data_files.FILES`` (``place``) from in this run."""
    return (SYNCED[1] if SYNCED else CARD_DATA_DIR) / place


MISSING_HELP = ("Choose File > Import card data from a folder... and pick the folder that holds "
                "cards, effects and card_art.")


def missing(folder=None):
    """What is absent from the card-data folder: names like 'the card file'."""
    return [f.words for f in FILES if f.needed
            and not (Path(folder) / f.place if folder else card_data_file(f.place)).is_file()]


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
