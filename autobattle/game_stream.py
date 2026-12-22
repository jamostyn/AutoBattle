"""Every line of each game, kept compressed beside its record ("everything that can be recorded about a
game should be").

The game record (game_record.py) holds what the program reads out of a game. This keeps the rest: every line the
log wrote for the game, of every kind (the GameState events, the repeated PowerTaskList lines, the option and
choice lines that show Discover offers and picks, cosmetic and sound lines), so nothing is thrown away and a
later, better reader can read the game again after its log is gone. File: <data folder>/games/<session>_g<N>.log.gz,
a gzip of plain Power.log lines, written once the game's record is saved (docs/DATA_FORMATS.md, "Game record").

- Lines are compressed as they are read (`Streams.add`), so a long log costs only its compressed size in memory.
- Personal data: player names become "Player1", "Player2", ... and account numbers 0 / 1, with every name the
  log showed for that game (export_game's rewriting). A line that still holds a BattleTag-like text or a short
  name after that stops the save of this file (the record is saved anyway and says so).
- Never shrunk: a file already holding more lines of the game is kept as it is.
"""

import gzip
import hashlib
import os
import threading
import zlib
from pathlib import Path

from . import compat
from .export_game import _anonymiser, _labels, _leftover

SUFFIX = ".log.gz"


class Streams:
    """The lines of each game a reader is fed, compressed. A line goes to the game being read when it was
    read; lines before the log's first game go to that first game. (Where the game writes its version and
    type lines just before the next game's CREATE_GAME, they end the previous game's file: kept, not lost.)"""

    def __init__(self):
        self.games = {}      # game number -> [compressor, chunks, lines]
        self._held = []      # lines before the first game

    def add(self, line, game):
        """`game`: the reader's game number after it read this line (0 before the first game)."""
        line = line.rstrip("\r\n")
        if game == 0:
            self._held.append(line)
            return
        lines, self._held = self._held + [line], []
        store = self.games.setdefault(game, [zlib.compressobj(6), [], 0])
        store[1].append(store[0].compress(("\n".join(lines) + "\n").encode("utf-8")))
        store[2] += len(lines)

    def text(self, game):
        """All of the game's lines so far, as one text ('' if none)."""
        store = self.games.get(game)
        if store is None:
            return ""
        copy = store[0].copy()
        data = b"".join(store[1]) + copy.flush()
        return zlib.decompress(data).decode("utf-8")


def stream_name(record_file):
    return Path(record_file).name[: -len(".json")] + SUFFIX


def save_stream(streams, game, names, target):
    """Write the game's lines, anonymised, to `target` (a .log.gz path). Returns a dict for the record:
    {"file", "lines", "sha256", "saved", "why"}. Never raises for a name left in a line: the file is then not
    written and "why" says so."""
    rewrite, labels = _anonymiser(sorted(names)), _labels(sorted(names))
    lines = [rewrite(line) for line in streams.text(game).splitlines()]
    info = {"file": Path(target).name, "lines": len(lines), "sha256": "", "saved": False, "why": ""}
    if not lines:
        info["why"] = "no lines"
        return info
    from .game_record import BATTLETAG   # one pattern for both files
    for line in lines:
        left = _leftover(labels, line) or (BATTLETAG.search(line) and BATTLETAG.search(line).group(0))
        if left:
            info["why"] = "a player name was still in a line after renaming; this file was not saved"
            return info
    text = "\n".join(lines) + "\n"
    info["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    old = read_stream(target)
    if old is not None and len(old.splitlines()) >= len(lines):
        info.update(lines=len(old.splitlines()), sha256=hashlib.sha256(old.encode("utf-8")).hexdigest(),
                    saved=True, why="kept (already held as much)")
        return info
    target = Path(target)
    temp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(temp, "wt", encoding="utf-8", newline="\n") as out:
            out.write(text)
        compat.replace_file(temp, target)
    except OSError as err:
        temp.unlink(missing_ok=True)
        info["why"] = f"could not be written: {err}"
        return info
    info["saved"] = True
    return info


def read_stream(path):
    """The text of a saved stream file, or None if there is none or it can't be read."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as source:
            return source.read()
    except (OSError, EOFError, ValueError):
        return None
