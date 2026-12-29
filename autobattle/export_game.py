"""Save a small, anonymous copy of one saved game log, for testing.

The copy is still a Power.log (same line format), so every reader and check
tool works on it unchanged. It keeps only what game_log.LogReader reads:
the GameState events of Battlegrounds games, plus the game-version, game-type
and player-name header lines. It drops everything else (the repeated
PowerTaskList lines, option lists, other game modes).

Personal identifiers are removed: each player name / BattleTag becomes
"Player1", "Player2", ...; a player's account number becomes 1 (a real
account) or 0 (the game's own), which is all the reader uses it for
(DATA_FORMATS.md, "Exporting a game for testing").

Files go to the test-copy folder (export_folder.py: the folder chosen in the app, else the project's
inbox/ from source, else <data folder>/exports) as <date>_<id>.log, one per saved game log (the date is the log's last-written day; the id is a short code of its
session name, so exporting the same game again replaces the file).
Run without the window:  python3 -m autobattle.export_game [session or file] [--list] [--out FOLDER]
"""

import hashlib
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .game_log import BATTLEGROUNDS, BUILD, CREATE_GAME, GAME_TYPE, LINE, PLAYER_NAME
from . import compat, export_folder
from .log_archive import all_logs, session_of
from .models import DataError

LABEL = "Player{}"
ACCOUNT = re.compile(r"(GameAccountId=\[hi=)(\d+)( lo=)\d+")
# Where a player's name can stand in an event line (the reader takes any other
# text for a player reference): TAG_CHANGE / BLOCK_START / SHOW_ENTITY entities.
NAMED_ENTITY = re.compile(r"(?:TAG_CHANGE Entity=(.+?) tag=|BLOCK_START BlockType=\w+ Entity=(.+?) EffectCardId="
                          r"|Updating Entity=(.+?) CardID=)")
MIN_PLAIN = 4  # names at least this long are also replaced anywhere in a line


@dataclass
class Export:
    path: Path
    games: int        # Battlegrounds games kept
    lines_in: int
    lines_kept: int
    names: int        # player names replaced

    def describe(self):
        if not self.lines_in:
            return f"Saved {self.path} (a saved game record: already anonymous, copied as it is)."
        return (f"Saved {self.path} ({self.games} game(s), {self.lines_kept} of {self.lines_in} lines, "
                f"{self.names} player name(s) replaced).")


def export_name(log):
    """<date>_<id>.log: the log's last-written day and a short code of its session."""
    day = time.strftime("%Y-%m-%d", time.localtime(Path(log).stat().st_mtime))
    return f"{day}_{hashlib.sha1(session_of(log).encode()).hexdigest()[:6]}.log"


def _kept_lines(log):
    """The lines worth keeping, as (line, in_battlegrounds) pairs; also counts lines read."""
    # The game writes CREATE_GAME (and the game's first ~200 setup lines)
    # BEFORE its GameType line, so a new game's lines wait until its type is
    # known: kept if it is Battlegrounds, dropped otherwise. If no GameType
    # line follows (logs written the other way round), the type seen just
    # before the game started decides.
    game_type = None
    waiting, before = None, None  # a new game's held lines; the type known when it started

    def settle(kind):
        for held in waiting or ():
            yield held if kind in BATTLEGROUNDS else None

    with open(log, encoding="utf-8", errors="replace") as source:
        for line in source:
            line = line.rstrip("\r\n")
            entry = LINE.match(line)
            if entry and CREATE_GAME.match(entry.group("body")):
                yield from settle(before)
                before, waiting = game_type, [line]
                continue
            kind = GAME_TYPE.search(line)
            if kind:
                game_type = kind.group(1)
                yield from settle(game_type)
                waiting = None
                yield line
            elif BUILD.search(line):
                yield line
            elif waiting is not None:
                waiting.append(line if (PLAYER_NAME.search(line) or entry) else None)
            elif game_type in BATTLEGROUNDS and (PLAYER_NAME.search(line) or entry):
                yield line
            else:
                yield None
        yield from settle(before)


def _player_names(log):
    """Every player name the reader could take from this log's kept lines."""
    names = []
    for line in _kept_lines(log):
        if line is None:
            continue
        found = PLAYER_NAME.search(line)
        candidates = [found.group(2)] if found else [
            g for m in NAMED_ENTITY.finditer(line) for g in m.groups() if g]
        for name in candidates:
            name = name.strip()
            if name and not name.isdigit() and name != "GameEntity" and not name.startswith("[") \
                    and name not in names:
                names.append(name)
    return names


def _labels(names):
    """name -> label. A BattleTag "Foo#1234" and its short form "Foo" (event lines
    often carry only that) are the same player and share one label."""
    by_person, labels = {}, {}
    for name in names:
        person = name.split("#")[0] or name
        by_person.setdefault(person, LABEL.format(len(by_person) + 1))
        labels[name] = by_person[person]
        labels.setdefault(person, by_person[person])
    return labels


def _anonymiser(names):
    """A function that rewrites one line: names to labels, account numbers to 0/1."""
    labels = _labels(names)
    longest_first = sorted(labels, key=len, reverse=True)
    in_place = re.compile(r"(=)(" + "|".join(re.escape(n) for n in longest_first) + r")(?=[\s\]]|$)") \
        if labels else None
    plain = [(n, labels[n]) for n in longest_first if len(n) >= MIN_PLAIN]

    def rewrite(line):
        if in_place:
            line = in_place.sub(lambda m: m.group(1) + labels[m.group(2)], line)
        for name, label in plain:
            if name in line:
                line = line.replace(name, label)
        return ACCOUNT.sub(lambda m: m.group(1) + ("0" if m.group(2) == "0" else "1") + m.group(3) + "0", line)
    return rewrite


def _leftover(labels, line):
    """A short name still standing as a whole word in the rewritten line, or None."""
    for name in labels:
        if len(name) < MIN_PLAIN and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", line):
            return name
    return None


def export_game(log, out_dir=None):
    """Write the anonymous test copy of one game log into out_dir (None: the test-copy folder,
    export_folder.export_folder()). Returns an
    Export. Raises DataError if the log can't be read, has no Battlegrounds
    game, or the copy can't be written."""
    log = Path(log)
    out_dir = export_folder.export_folder() if out_dir is None else Path(out_dir)
    if log.suffix.lower() == ".json":
        return _copy_record(log, out_dir)
    try:
        names = _player_names(log)
        rewrite, labels = _anonymiser(names), _labels(names)
        target = out_dir / export_name(log)
        out_dir.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp")
        total = kept = games = 0
        try:
            with open(temp, "w", encoding="utf-8", newline="\n") as out:
                for line in _kept_lines(log):
                    total += 1
                    if line is not None:
                        kept += 1
                        games += bool(LINE.match(line) and CREATE_GAME.match(LINE.match(line).group("body")))
                        line = rewrite(line)
                        left = _leftover(labels, line)
                        if left:
                            raise DataError(f"The player name {left!r} is still in a line after renaming; "
                                            "no copy was saved, because it might carry a personal name.")
                        out.write(line + "\n")
            if not games:
                raise DataError(f"No Battlegrounds game in {log}: nothing to save.")
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        compat.replace_file(temp, target)
    except OSError as err:
        raise DataError(f"Could not save a test copy of {log}: {err}") from err
    return Export(target, games, total, kept, len(names))


def _copy_record(record, out_dir):
    """A saved game record (game_record.py) is already anonymous (no names, labels only), so its test copy is
    the same file in out_dir. Refuses a file that holds a BattleTag-like text."""
    try:
        text = record.read_text(encoding="utf-8")
        if re.search(r"\w+#\d{3,}", text):
            raise DataError(f"{record} holds a BattleTag-like text; no copy was saved.")
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / record.name
        temp = target.with_suffix(".tmp")
        temp.write_text(text, encoding="utf-8")
        compat.replace_file(temp, target)
    except OSError as err:
        raise DataError(f"Could not save a test copy of {record}: {err}") from err
    return Export(target, 1, 0, 0, 0)


def choose_log(choice, logs):
    """The log to export: None = the newest; a file path; or part of a session
    name (the newest match). `logs` is newest first."""
    if not choice:
        if not logs:
            raise DataError("No saved game logs found.")
        return Path(logs[0])
    if Path(choice).is_file():
        return Path(choice)
    matches = [Path(p) for p in logs if choice in session_of(p)]
    if not matches:
        raise DataError(f"No saved game log matches {choice!r}. Use --list to see them.")
    return matches[0]


def _split_out(args):
    """(args without --out FOLDER, the folder or None)."""
    if "--out" not in args:
        return args, None
    at = args.index("--out")
    if at + 1 >= len(args):
        raise DataError("--out needs a folder: --out FOLDER")
    return args[:at] + args[at + 2:], args[at + 1]


def main(argv=None, logs=None, out_dir=None):
    """out_dir: replaces the setting (tests); --out FOLDER on the command line does too."""
    args = list(sys.argv[1:] if argv is None else argv)
    found = list(all_logs() if logs is None else logs)
    try:
        args, named = _split_out(args)
        if named:
            out_dir = export_folder.check(named)
        if "--list" in args:
            for path in found:
                print(session_of(path))
            return 0
        choice = next((a for a in args if not a.startswith("--")), None)
        print(export_game(choose_log(choice, found), out_dir).describe())
        return 0
    except DataError as problem:
        print(problem, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
