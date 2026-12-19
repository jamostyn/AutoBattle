"""Keep copies of the game's logs, because the game deletes old ones.

The game writes one folder per session (Logs/<session>/Power.log) and,
when it starts, deletes the oldest folders (seen 2026-12-10: the two oldest
of eight went). So the program copies every Power.log it can see into the
saved <logs folder>/<session>/Power.log, and lists those copies alongside the
game's own logs.

A session's log only grows while the game writes it, so a copy is brought
up to date by adding the bytes it lacks (cheap even for a 165 MB log seen
again). No window and no thread here: gui/ decides when to save.

Each session can be marked "keep" or "get rid of" (<logs folder>/decisions.json);
nothing is marked on its own, so an unmarked session is undecided. A
session marked "get rid of" is no longer copied, and its saved copy goes
only when the user asks (delete_dropped); the game's own file is never touched.
"""

import json
import shutil
from pathlib import Path

from .data_folder import DATA_FOLDER_FILE, LOGS_DIR_ENV, default_data_folder, logs_dir  # noqa: F401
from .importer import LOG_NAME, find_logs
from .models import DataError

ARCHIVE_DIR = logs_dir()  # the ONE setting for the saved logs: see data_folder.py
# Where saved game records (game_record.py) go: next to logs/ and exports/, in the data folder.
GAMES_DIR = ARCHIVE_DIR.parent / "games"
# Where the turn replay's search results go (dev only, R152; autobattle/dev_only/turn_job.py), beside games/.
TURN_REPLAYS_DIR = ARCHIVE_DIR.parent / "turn-replays"
CHUNK = 4 << 20   # bytes copied per read
DECISIONS_NAME = "decisions.json"
KEEP, DROP = "keep", "drop"
DECISION_LABELS = {None: "undecided", KEEP: "keep", DROP: "get rid of"}


def session_of(log):
    """A log's session name: its folder's name."""
    return Path(log).parent.name


def load_decisions(archive=ARCHIVE_DIR):
    """session -> KEEP or DROP. Unmarked sessions are absent (undecided)."""
    path = Path(archive) / DECISIONS_NAME
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise DataError(f"Could not read the keep/get-rid-of list {path}: {err}") from err
    if not isinstance(data, dict):
        raise DataError(f"The keep/get-rid-of list {path} is not a list of sessions.")
    return {s: d for s, d in data.items() if d in (KEEP, DROP)}


def set_decision(session, decision, archive=ARCHIVE_DIR):
    """Mark a session KEEP or DROP, or None to make it undecided again."""
    if decision not in DECISION_LABELS:
        raise DataError(f"Unknown choice {decision!r} for a game log.")
    decisions = load_decisions(archive)
    if decision is None:
        decisions.pop(session, None)
    else:
        decisions[session] = decision
    path = Path(archive) / DECISIONS_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(decisions, indent=1, sort_keys=True), encoding="utf-8")


def delete_dropped(archive=ARCHIVE_DIR):
    """Delete the saved copies of sessions marked DROP (only inside the
    archive; the game's own logs are left alone). Returns the sessions whose
    copies went. The mark stays, so they are not copied again."""
    gone = []
    for session, decision in sorted(load_decisions(archive).items()):
        folder = Path(archive) / session
        if decision != DROP or folder.parent != Path(archive) or not folder.is_dir():
            continue
        try:
            shutil.rmtree(folder)
        except OSError as err:
            raise DataError(f"Could not delete the saved copy {folder}: {err}") from err
        gone.append(session)
    return gone


def _copy_new_bytes(source, target):
    """Make `target` a copy of `source`, adding only what it lacks. A target
    bigger than the source (not the same log) is replaced whole."""
    size = target.stat().st_size if target.is_file() else 0
    total = source.stat().st_size
    if size == total:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    if size > total:
        size = 0
    with open(source, "rb") as src, open(target, "r+b" if size else "wb") as out:
        src.seek(size)
        out.seek(size)
        shutil.copyfileobj(src, out, CHUNK)
        out.truncate()
    shutil.copystat(source, target)  # keep the game's time: logs are listed newest first
    return True


def save_logs(logs=None, archive=ARCHIVE_DIR):
    """Copy every game log (default: find_logs()) into the archive, named by
    its session folder. Returns the copies that changed. Raises DataError
    naming the log if one can't be read or written."""
    changed = []
    dropped = {s for s, d in load_decisions(archive).items() if d == DROP}
    for log in (find_logs() if logs is None else logs):
        log = Path(log)
        if Path(archive) in log.parents:
            continue  # already one of our copies
        if session_of(log) in dropped:
            continue  # the user chose to get rid of it
        target = Path(archive) / log.parent.name / LOG_NAME
        try:
            if _copy_new_bytes(log, target):
                changed.append(target)
        except OSError as err:
            raise DataError(f"Could not save a copy of {log}: {err}") from err
    return changed


def still_there(log, archive=ARCHIVE_DIR):
    """The log to read now: the game deletes old session folders when it starts,
    so a game log listed earlier may be gone; then its saved copy is used."""
    log = Path(log)
    if log.is_file():
        return log
    saved = Path(archive) / log.parent.name / LOG_NAME
    if saved.is_file():
        return saved
    raise DataError(f"The game has deleted {log.parent.name} and there is no saved copy of it. "
                    "Press \"Look again\" to refresh the list.")


def all_logs(logs=None, archive=ARCHIVE_DIR):
    """The game's logs plus saved copies of sessions the game has deleted,
    newest first. A session still in the game's folder is listed once (the
    game's own file)."""
    live = list(find_logs() if logs is None else logs)
    sessions = {Path(p).parent.name for p in live}
    saved = [p for p in Path(archive).glob(f"*/{LOG_NAME}") if p.is_file() and p.parent.name not in sessions]
    return sorted([Path(p) for p in live] + saved, key=lambda p: p.stat().st_mtime, reverse=True)
