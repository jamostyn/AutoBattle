"""Where the user's own data folder is: the leaf both ``log_archive`` and ``paths`` use
(no other module imports needed, so neither can form an import loop)."""

import os
from pathlib import Path

from . import compat

# The ONE setting for where saved logs and decisions.json live (user data stays
# outside the code folder). Order: env AUTOBATTLE_LOGS_DIR (the logs folder itself;
# tests set it to a scratch folder), else the data folder named in the git-ignored one-line
# file data_folder.local.txt (project root; Jack's own path, so it never ships),
# else the standard app-data folder. Logs always sit in <data folder>/logs.
LOGS_DIR_ENV = "AUTOBATTLE_LOGS_DIR"
DATA_FOLDER_FILE = Path(__file__).resolve().parent.parent / "data_folder.local.txt"


def default_data_folder():
    """The data folder: named in data_folder.local.txt, else the OS app-data folder."""
    try:
        named = DATA_FOLDER_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        named = ""
    if named:
        return Path(named).expanduser()
    return compat.user_data_folder()


def logs_dir():
    """The saved-logs folder: env LOGS_DIR_ENV, else <data folder>/logs."""
    return Path(os.environ.get(LOGS_DIR_ENV) or default_data_folder() / "logs")

