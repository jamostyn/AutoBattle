"""The only way a development script gets game logs: files inside the workspace, `inbox/` unless told otherwise.

The game's own log folder and the saved logs are outside the workspace and off limits to these scripts (LOCK.md
there). Every path is checked before anything is opened or listed: first as written, then through each link in
it, without looking at what a link points to. The app does not use this module; it reads the game's folder.
A dev tool (tools/): the app never imports it.
"""

import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
INBOX_DIR = PROJECT / "inbox"
# The workspace is the nearest folder above that holds LOCK.md; a copy of the project elsewhere is its own.
ROOT = next((folder for folder in PROJECT.parents if (folder / "LOCK.md").is_file()), PROJECT)
LOGS_OPTION = "--logs"
MAX_LINKS = 40


def inside(path):
    """The real path (no links left in it) if it is in the workspace; otherwise stops the program, saying why."""
    root = str(ROOT)
    asked, now = path, os.path.abspath(path)
    for _ in range(MAX_LINKS):
        if os.path.normcase(now) != os.path.normcase(root) and \
                not os.path.normcase(now).startswith(os.path.normcase(root.rstrip(os.sep) + os.sep)):
            raise SystemExit(f"Refused: {asked} is outside the workspace, or a link that leads out of it.\n"
                             f"This script only reads files in {root} (normally the project's inbox folder). Nothing was read.")
        parts, here = Path(now[len(root):].strip(os.sep)).parts, root
        for number, part in enumerate(parts):
            here = os.path.join(here, part)
            if os.path.islink(here) or getattr(os.path, "isjunction", lambda _: False)(here):
                target = os.readlink(here).removeprefix("\\\\?\\")   # Windows writes a link's target with this in front
                now = os.path.abspath(os.path.join(os.path.dirname(here), target, *parts[number + 1:]))
                break
        else:
            return Path(now)
    raise SystemExit(f"Refused: {asked} goes through too many links.")


def files_in(folder=None):
    """Every file directly in the folder (default: the inbox) in name order, hidden ones left out. One that is a
    link out of the workspace stops the program."""
    folder = inside(INBOX_DIR if folder is None else folder)
    entries = [inside(folder / name) for name in sorted(os.listdir(folder)) if not name.startswith(".")] \
        if folder.is_dir() else []
    return [entry for entry in entries if entry.is_file()]


def game_logs(folder=None):
    """The `.log` files in the folder, and the Power.log of each game session folder in it."""
    folder = inside(INBOX_DIR if folder is None else folder)
    found = [path for path in files_in(folder) if path.suffix == ".log"]
    for name in sorted(os.listdir(folder)) if folder.is_dir() else []:
        session = inside(folder / name)
        if not name.startswith(".") and session.is_dir():
            log = inside(session / "Power.log")
            found += [log] if log.is_file() else []
    return found


def logs_for(argv):
    """The logs a script was asked for: takes `--logs FOLDER` out of its arguments (none: the inbox)."""
    if LOGS_OPTION not in argv:
        return game_logs()
    at = argv.index(LOGS_OPTION)
    if at + 1 >= len(argv):
        raise SystemExit(f"{LOGS_OPTION} needs a folder in the workspace.")
    folder = argv[at + 1]
    del argv[at:at + 2]
    return game_logs(folder)


def log_name(path):
    """What a log is called in the output: its session folder, or its own name."""
    path = Path(path)
    return path.parent.name if path.name == "Power.log" else path.stem


def one_log(logs, text):
    """The one log whose name holds this text."""
    found = [path for path in logs if text in log_name(path)]
    if len(found) != 1:
        raise SystemExit(f"{len(found)} logs match {text!r}. Here: " + ", ".join(map(log_name, logs)))
    return found[0]
