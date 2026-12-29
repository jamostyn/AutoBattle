"""Following the game's log while it is being written, and turning a logged
combat into win odds, with no window. Every front end uses this the same way:
the main window's import, a future overlay, or a script. Nothing here draws,
asks, sleeps or starts a thread, so the caller decides how to wait (a timer
in a window, a background thread, a loop in a script).

Typical use (an overlay's timer, every half second):
    follower = LogFollower(find_logs()[0])
    for combat in follower.poll():
        stats = odds(combat, library, cards, catalog, stop=lambda: closing)
What is on the board right now (between combats too): `board_now.board_now(follower.reader)`.
"""

from pathlib import Path

from . import vocabulary as V
from .card_effects import add_pool, apply_catalog, build_creations, resolve_copies
from .card_file import VARIANT_SEP, unlock_turn
from .game_log import LogReader
from .importer import auto_match, to_warband
from .log_stats import patched
from .models import DataError
from .simulate import DEFAULT_RUNS, run_many


class LogFollower:
    """Reads a Power.log a piece at a time as the game writes it. `poll()`
    never blocks: it reads what was added since the last call and returns
    the combats that began in it. The first call reads the whole file so
    far (the reader needs the game's history), so it may return old combats;
    an overlay usually shows only the last one."""

    def __init__(self, path, reader_class=LogReader):
        """reader_class: LogReader, or a subclass that follows more (the overlay passes StoryReader for results)."""
        self.path = Path(path)
        self._reader_class = reader_class
        self._restart()

    def _restart(self):
        self._reader = self._reader_class()
        self._position = 0      # bytes of the file already read
        self._partial = b""     # an unfinished last line, kept until it ends
        self._returned = 0      # combats already handed out
        self.size = 0           # file size at the last poll

    @property
    def card_names(self):
        """Card id -> name, from every reference seen so far."""
        return self._reader.card_names

    @property
    def reader(self):
        """The LogReader with the game as read so far (its objects, zones, owners)."""
        return self._reader

    @property
    def behind(self):
        """Bytes the game has written that poll() has not read yet."""
        return max(self.size - self._position, 0)

    def poll(self, max_bytes=None):
        """max_bytes: read at most this much now, so a window stays responsive
        while it catches up on a large log; None reads everything."""
        try:
            size = self.path.stat().st_size
        except OSError:
            return []  # not written yet, or moved away: try again next time
        if size < self._position:  # the file was started over: so is the reading
            self._restart()
        self.size = size
        if size == self._position:
            return []
        wanted = size - self._position
        if max_bytes is not None:
            wanted = min(wanted, max_bytes)
        try:
            with open(self.path, "rb") as log:
                log.seek(self._position)
                chunk = log.read(wanted)
        except OSError as err:
            raise DataError(f"Could not read the game log {self.path}: {err}") from err
        self._position += len(chunk)
        # Split on bytes so a letter cut in two between reads is not garbled.
        *lines, self._partial = (self._partial + chunk).split(b"\n")
        for line in lines:
            self._reader.feed(line.decode("utf-8", errors="replace") + "\n")
        new = self._reader.combats[self._returned:]
        self._returned = len(self._reader.combats)
        return new


def prepare(combat, library, cards, catalog):
    """Match every game card in the combat to a library item, adding any the
    card file knows, and fill in catalog effects. Returns (added, filled)
    names. auto_match saves the library; catalog effects are not saved."""
    sides = [combat.you, combat.opponent]
    mark_locked(sides, cards or {}, getattr(combat, "turn", None))
    added = auto_match(sides, library, cards, set(catalog)) if cards else []
    if cards and (resolve_copies(sides, library, cards, catalog) + len(add_pool(library, cards))):
        library.save()  # minions made for copied deathrattles and the shop pool
    filled = apply_catalog(library, cards, catalog) if cards else []
    if cards and build_creations(sides, library, cards, catalog):
        library.save()  # minions made of two parts
    return added, filled


def mark_locked(sides, cards, turn):
    """Mark ("locked") each hero power whose text says it unlocks on a later turn than this fight's: it does
    nothing yet, so to_warband leaves it out. The log marks only your own (game_log.LOCKED_TAG), not the
    opponent's fight copy. turn None (not known): nothing is marked."""
    for side in sides:
        for entry in side.player_cards:
            info = cards.get(entry["card"].split(VARIANT_SEP)[0])
            if turn and info and entry["kind"] == V.HERO_POWER and unlock_turn(info) > turn:
                entry["locked"] = True


def warbands_for(combat, library, names=None):
    """Both sides as unsaved warbands (you, opponent). Raises DataError if a
    game card is still unmatched (to_warband checks)."""
    sides = []
    for who, side in (("you", combat.you), ("opponent", combat.opponent)):
        warband = to_warband(side, f"Game {combat.game} combat {combat.number} ({who})", library, names)
        warband.build = combat.build
        sides.append(warband)
    return tuple(sides)


def odds(combat, library, cards, catalog, runs=DEFAULT_RUNS, seed=None, stop=None, names=None):
    """Win odds for a logged combat: you are side A, the opponent side B.
    stop: optional function; when it returns True the runs end early and
    the counts so far are returned (Stats.runs says how many)."""
    prepare(combat, library, cards, catalog)
    you, opponent = warbands_for(combat, library, names)
    # The log's base stats for cards the game changed (never written to the library itself).
    minions, _ = patched(library.minions, library.card_ids, getattr(combat, "base_stats", {}), cards or {})
    return run_many(minions, you, opponent, runs, seed=seed, scripts=library.scripts,
                    player_cards=library.player_cards, stop=stop,
                    damage_cap=getattr(combat, "damage_cap", None))
