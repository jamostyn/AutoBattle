"""Where the user's own data folder is: the leaf both ``log_archive`` and ``paths`` use
(no other module imports needed, so neither can form an import loop).

ONE data folder for the installed app and for running from source. Final order:
  1. env AUTOBATTLE_LOGS_DIR (the logs folder itself; tests set it to a scratch folder),
  2. the one line in git-ignored ``data_folder.local.txt`` (project root, source copy only; the
     personal path never ships),
  3. the folder saved by File > Choose data folder... (``data_folder.json`` in the fixed OS
     user folder, so it is found before any data folder is known),
  4. the OS app-data folder.
Logs sit in ``<data folder>/logs``, records in ``games``, test copies in ``exports``.
Choosing a folder never moves or deletes anything; ``copy_over`` copies what the new folder lacks.
"""

import json
import os
import shutil
from pathlib import Path

from . import compat
from .models import DataError

LOGS_DIR_ENV = "AUTOBATTLE_LOGS_DIR"
DATA_FOLDER_FILE = Path(__file__).resolve().parent.parent / "data_folder.local.txt"
POINTER_NAME = "data_folder.json"
COPIED = ("logs", "games")   # the folders copy_over brings across
SOURCES = ("env", "local file", "saved choice", "OS default")


def pointer_file():
    """The saved choice's file: always in the OS user folder, whatever data folder is in use."""
    return compat.user_data_folder() / POINTER_NAME


def _read_pointer(pointer=None):
    try:
        data = json.loads(Path(pointer or pointer_file()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def saved_folder(pointer=None):
    """The folder chosen in the app, or None."""
    named = _read_pointer(pointer).get("data_folder")
    return Path(named).expanduser() if isinstance(named, str) and named.strip() else None


def _local_folder(local_file=None):
    try:
        named = Path(local_file or DATA_FOLDER_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return Path(named).expanduser() if named else None


def resolve(env=None, local_file=None, pointer=None, os_folder=None):
    """(data folder, source) by the order above. Arguments replace the real places (tests)."""
    env = os.environ.get(LOGS_DIR_ENV) if env is None else env
    if env:
        return Path(env).parent, SOURCES[0]
    local = _local_folder(local_file)
    if local:
        return local, SOURCES[1]
    saved = saved_folder(pointer)
    if saved:
        return saved, SOURCES[2]
    return Path(os_folder or compat.user_data_folder()), SOURCES[3]


def default_data_folder():
    """The data folder by layers 2 to 4 (the env names the logs folder only: see ``logs_dir``)."""
    return resolve(env="")[0]


def logs_dir():
    """The saved-logs folder: env LOGS_DIR_ENV, else <data folder>/logs."""
    return Path(os.environ.get(LOGS_DIR_ENV) or default_data_folder() / "logs")


def save_choice(folder, pointer=None):
    """Remember ``folder`` as the data folder (made if absent). A different folder from the
    saved one makes a new offer to copy possible. Raises DataError if it can't be saved."""
    folder = Path(folder).expanduser()
    pointer = Path(pointer or pointer_file())
    try:
        folder.mkdir(parents=True, exist_ok=True)
        pointer.parent.mkdir(parents=True, exist_ok=True)
        data = _read_pointer(pointer)
        if data.get("data_folder") != str(folder):
            data.pop("offered_for", None)
        data["data_folder"] = str(folder)
        temporary = pointer.with_name(pointer.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        compat.replace_file(temporary, pointer)
    except OSError as err:
        raise DataError(f"Could not save the data folder choice ({folder}): {err}") from err


def clear_choice(pointer=None):
    """Forget the folder chosen in the app (and the copy-offer note for it); every other key in the
    file stays. Nothing is moved or deleted in any data folder. Harmless when nothing is set.
    Raises DataError if the file can't be written."""
    pointer = Path(pointer or pointer_file())
    data = _read_pointer(pointer)
    if "data_folder" not in data and "offered_for" not in data:
        return
    data.pop("data_folder", None)
    data.pop("offered_for", None)
    try:
        temporary = pointer.with_name(pointer.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        compat.replace_file(temporary, pointer)
    except OSError as err:
        raise DataError(f"Could not reset the data folder choice: {err}") from err


def _files(root):
    """Every file under the COPIED folders of ``root``, as paths relative to ``root``."""
    return [p.relative_to(root) for name in COPIED if (root / name).is_dir()
            for p in (root / name).rglob("*") if p.is_file()]


def missing_files(old, new):
    """Relative paths of files in ``old`` (logs, games) that ``new`` lacks."""
    old, new = Path(old), Path(new)
    if old.resolve() == new.resolve() or not old.is_dir():
        return []
    return [rel for rel in _files(old) if not (new / rel).exists()]


def offer_due(old, new, pointer=None):
    """Files to offer to copy, or [] when there are none or the offer was already made for ``new``."""
    if _read_pointer(pointer).get("offered_for") == str(new):
        return []
    return missing_files(old, new)


def mark_offered(new, pointer=None):
    """Remember that the copy offer for ``new`` was made (accepted or not)."""
    pointer = Path(pointer or pointer_file())
    data = _read_pointer(pointer)
    data["offered_for"] = str(new)
    try:
        pointer.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def copy_over(old, new):
    """Copy files ``new`` lacks from ``old``; never overwrite, move or delete. Returns how many
    were copied. Repeatable: a second run finds nothing left."""
    count = 0
    for rel in missing_files(old, new):
        target = Path(new) / rel
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(old) / rel, target)
        except OSError as err:
            raise DataError(f"Could not copy {rel} to {new}: {err}") from err
        count += 1
    return count
