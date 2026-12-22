"""Where test copies (export_game.py) are saved: ONE setting, chosen in the app with
File > "Choose test-copy folder..." and saved with the other per-device choices, as a key in
``data_folder.json`` in the OS user folder (data_folder.py).

Order for the folder:
  1. the saved choice;
  2. running from source: the project's own ``inbox/`` (known from where the code sits);
  3. the installed app: ``<data folder>/exports`` (it cannot know where the workspace is), and the
     first "Save a test copy" offers once to pick a folder (``offer_due`` / ``mark_offered``).
A chosen folder must already exist and be writable (a missing one, say an unplugged drive, is
reported instead of being made again somewhere unexpected); a default folder is made on first use.
"""

import json
import os
from pathlib import Path

from . import compat, data_folder
from .models import DataError

KEY, OFFERED = "test_copy_folder", "test_copy_offered"
PROJECT_INBOX = Path(__file__).resolve().parent.parent / "inbox"
SOURCES = ("saved choice", "project inbox", "data folder")


def saved_folder(pointer=None):
    """The folder chosen in the app, or None."""
    named = data_folder._read_pointer(pointer).get(KEY)
    return Path(named).expanduser() if isinstance(named, str) and named.strip() else None


def default_folder(frozen=None, inbox=None, data=None):
    """(folder, source) when nothing is saved: the project inbox from source, else <data folder>/exports."""
    frozen = compat.IS_FROZEN if frozen is None else frozen
    if not frozen:
        return Path(inbox or PROJECT_INBOX), SOURCES[1]
    return Path(data or data_folder.default_data_folder()) / "exports", SOURCES[2]


def resolve(pointer=None, **where):
    """(folder, source) by the order above; ``where`` replaces the real places (tests)."""
    saved = saved_folder(pointer)
    return (saved, SOURCES[0]) if saved else default_folder(**where)


def check(folder, must_exist=True):
    """The folder as a Path, or DataError saying plainly what is wrong with it."""
    folder = Path(folder).expanduser()
    if not folder.exists():
        if must_exist:
            raise DataError(f"The test-copy folder {folder} does not exist. Create it, or choose another "
                            "(File > Choose test-copy folder...).")
        return folder
    if not folder.is_dir():
        raise DataError(f"The test-copy folder {folder} is a file, not a folder.")
    if not os.access(folder, os.W_OK):
        raise DataError(f"The test-copy folder {folder} cannot be written to (no permission).")
    return folder


def export_folder(pointer=None, **where):
    """The folder test copies go to now, checked (a chosen one must exist; a default is made if absent)."""
    folder, source = resolve(pointer, **where)
    if source == SOURCES[0]:
        return check(folder)
    folder.mkdir(parents=True, exist_ok=True)
    return check(folder)


def save_choice(folder, pointer=None):
    """Remember ``folder`` (must exist and be writable) as the test-copy folder. Raises DataError."""
    folder = check(folder)
    pointer = Path(pointer or data_folder.pointer_file())
    try:
        data = data_folder._read_pointer(pointer)
        data[KEY] = str(folder)
        pointer.parent.mkdir(parents=True, exist_ok=True)
        temporary = pointer.with_name(pointer.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        compat.replace_file(temporary, pointer)
    except OSError as err:
        raise DataError(f"Could not save the test-copy folder choice ({folder}): {err}") from err


def clear_choice(pointer=None):
    """Forget the chosen test-copy folder; every other key in the file stays. Harmless when nothing is set.
    Raises DataError if the file can't be written."""
    pointer = Path(pointer or data_folder.pointer_file())
    data = data_folder._read_pointer(pointer)
    if KEY not in data:
        return
    del data[KEY]
    try:
        temporary = pointer.with_name(pointer.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        compat.replace_file(temporary, pointer)
    except OSError as err:
        raise DataError(f"Could not reset the test-copy folder choice: {err}") from err


def offer_due(pointer=None, frozen=None):
    """True once, in the installed app, until a folder is chosen or the offer was made."""
    frozen = compat.IS_FROZEN if frozen is None else frozen
    return frozen and saved_folder(pointer) is None and not data_folder._read_pointer(pointer).get(OFFERED)


def mark_offered(pointer=None):
    """Remember that the offer was made (taken or not). Never raises."""
    pointer = Path(pointer or data_folder.pointer_file())
    data = data_folder._read_pointer(pointer)
    data[OFFERED] = True
    try:
        pointer.parent.mkdir(parents=True, exist_ok=True)
        pointer.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass
