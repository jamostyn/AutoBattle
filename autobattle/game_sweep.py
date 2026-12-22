"""Every game in every log saved as a record, without anyone asking.

The overlay saves the games of the log it follows (game_record.GameRecorder), but only while it is open. This
goes over ALL the logs (the game's own and the saved copies, log_archive.all_logs) and saves a record of each
game in them (game_record.convert_log). It runs when the app starts and every few minutes after (no window, no
thread here: gui/log_saver.py decides when).

- Nothing is read twice: <games folder>/read_logs.state holds, per log, [its size when last read, the record
  version it was read into]; a log of the same size read into this program's version is skipped. A log read
  by an older program (or with an older record version) is read again once, so its games are upgraded
  (game_record.save_record keeps a checked copy of each older record). Older state files hold the size alone:
  read as version 2. A log that grew is read again (its running game is saved as incomplete, then
  complete once the game-over line is there; a record is never replaced by less, game_record.save_record).
- A log written to in the last QUIET seconds is skipped: its game is running and the overlay saves it (reading
  a 150 MB log every few minutes would be wasted work). It is read once the game has been quiet.
- A log marked "get rid of" (log_archive) is skipped. A log that can't be read does not stop the others; the
  first problem is raised at the end, together with a plain sentence about any old record an upgrade left as
  it was because the new reading differed (game_record.not_upgraded; said every run while those files exist).
"""

import json
import os
import time
from pathlib import Path

from . import compat
from .game_record import VERSION, convert_log, not_upgraded, not_upgraded_text
from .log_archive import ARCHIVE_DIR, GAMES_DIR, DROP, all_logs, load_decisions, session_of
from .models import DataError

STATE_NAME = "read_logs.state"   # not .json: the replay tab lists the games folder's .json files
QUIET = 120                      # seconds a log must have been left alone before it is read


def _load_state(folder):
    try:
        data = json.loads((Path(folder) / STATE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    state = {}
    for session, value in data.items():
        if isinstance(value, int):
            state[session] = [value, 2]   # written by earlier versions: records of version 2
        elif isinstance(value, list) and len(value) == 2 and all(isinstance(v, int) for v in value):
            state[session] = value
    return state


def _save_state(folder, state):
    folder = Path(folder)
    target, temp = folder / STATE_NAME, folder / f"{STATE_NAME}.{os.getpid()}.tmp"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        compat.replace_file(temp, target)
    except OSError as err:
        temp.unlink(missing_ok=True)
        raise DataError(f"Could not note which game logs were read ({target}): {err}") from err


def record_all(logs=None, archive=ARCHIVE_DIR, games=GAMES_DIR, cards=None, now=time.time, quiet=QUIET):
    """Save a record of every game in every log that is new or grew since it was last read. Returns the Saved
    of every game written or kept. cards: card id -> CardInfo (for the lobby types; {} without the card file).
    Raises DataError (after going through all the logs) if something could not be read or written."""
    state = _load_state(games)
    dropped = {s for s, d in load_decisions(archive).items() if d == DROP}
    saved, problems = [], []
    for log in all_logs(logs, archive):
        session = session_of(log)
        try:
            stat = Path(log).stat()
        except OSError:
            continue
        if session in dropped or state.get(session) == [stat.st_size, VERSION] or now() - stat.st_mtime < quiet:
            continue
        try:
            saved += convert_log(log, games, cards)
            state[session] = [stat.st_size, VERSION]   # the size before reading: what grew meanwhile is read next time
            _save_state(games, state)
        except DataError as problem:
            problems.append(str(problem))
    kept_old = not_upgraded_text(not_upgraded(games), games)   # said every run while such files are there
    if problems or kept_old:
        text = problems[0] + (f" (and {len(problems) - 1} more)" if len(problems) > 1 else "") if problems else ""
        raise DataError("\n".join(filter(None, [text, kept_old])))
    return saved
