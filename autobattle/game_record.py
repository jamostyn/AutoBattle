"""Each finished Battlegrounds game saved once, in the app's own format.

When the game writes its game-over line, the program reads that whole game from
the readers it already has (game_story's StoryReader, which is a game_log
LogReader) and writes ONE file per game, <data folder>/games/<session>_g<N>.json
(log_archive.GAMES_DIR). The record is what the replay viewer, the test-copy
button and the inbox check can read when the game's own log is gone. Layout:
docs/DATA_FORMATS.md, "Game record".

- Reading a log twice gives the same record: the record is built only from the
  reader's results, never from a second parser. Loading it gives back the same
  Combat / Turn / DuosCombat objects the log reader makes.
- Personal data: no player names or BattleTags are written. Players are labels
  ("You", "Player<number>": the log's player number). A name the log tied to a
  card by mistake is replaced by the card id, and a BattleTag-looking text
  stops the save.
- Writes are atomic (temp file, then replace) and never leave a record with
  less data than before (`save_record`).
- A game that never ends (crash, disconnect) is saved as incomplete when the
  next game starts or the log closes (`GameRecorder`).
- The odds a record holds are the simulator's own numbers as the overlay showed
  them: no real result is judged against them.

Command line:  python3 -m autobattle.game_record [session or file] [--all] [--list]
"""

import json
import os
import re
import sys
import threading
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import compat
from . import vocabulary as V
from .board_now import Seen
from .export_game import choose_log
from .game_log import DUOS_GAME_TYPES, Combat, DuosCombat, LoggedMinion, LoggedSide
from . import game_stream
from .game_story import GameStory, Minion, StoryReader, Turn, trimmed_turns
from .opponents import Rival
from .log_archive import GAMES_DIR, all_logs, session_of
from .models import DataError

FORMAT, VERSION = "autobattler-game-record", 3
READS = (1, 2, 3)   # versions this program loads; 1 lacks the per-turn lobby and refresh gold, 2 the shop steps
BATTLETAG = re.compile(r"\w+#\d{3,}")
SUFFIX = ".json"


def is_record(path):
    """True for a file the program should read as a game record (not a Power.log)."""
    return Path(path).suffix.lower() == SUFFIX


def record_name(session, game):
    return f"{re.sub(r'[^A-Za-z0-9_.-]', '_', session or 'log')}_g{game}{SUFFIX}"


# --- building a record from a reader -------------------------------------------------------------
class _Names:
    """Which card ids a record uses, and the player names that must not appear in it."""

    def __init__(self, reader):
        names = set(reader.player_names)
        self.banned = names | {n.split("#")[0] for n in names if n.split("#")[0]}
        self.used = set()

    def seen(self, item):
        self.used.add(item.card_id)
        return [self.clean(item.name, item.card_id), item.card_id]

    def minion(self, item):
        self.used.add(item.card_id)
        return [self.clean(item.name, item.card_id), item.card_id, item.attack, item.health]

    def rival(self, item):
        """A lobby row: the fields of opponents.Rival in their order (DATA_FORMATS "Game record")."""
        self.used.add(item.hero)
        return [item.player, item.hero, self.clean(item.hero_name, item.hero), item.hero_power, item.health,
                item.armor, item.tier, item.place, item.triples, item.role]

    def clean(self, name, card_id):
        return card_id if name in self.banned or BATTLETAG.search(name or "") else name


def _side_ids(side, used):
    for minion in (*side.minions, *side.hand):
        used.add(minion.card_id)
        used.update(a["card"] for a in minion.attached)
    used.update(p["card"] for p in side.player_cards)
    used.add(side.hero_card)


def _turn_dict(turn, names):
    return {
        "number": turn.number, "tier": turn.tier,
        "taverns": [[names.seen(s) for s in shop] for shop in turn.taverns],
        "tavern_spells": [[names.seen(s) for s in shop] for shop in turn.tavern_spells],
        "bought": [names.seen(s) for s in turn.bought], "sold": [names.seen(s) for s in turn.sold],
        "levelled_to": list(turn.levelled_to), "refreshes": turn.refreshes,
        "warband": [names.minion(m) for m in turn.warband],
        "opponent": names.clean(turn.opponent, turn.opponent),
        "opponent_warband": [names.minion(m) for m in turn.opponent_warband],
        "attacks": [[names.minion(a), names.minion(d), side] for a, d, side in turn.attacks],
        "result": turn.result, "damage": turn.damage, "combat_number": turn.combat_number,
        "lobby": [names.rival(r) for r in turn.lobby],
        "opponent_player": turn.opponent_player,
        "refresh_log": [list(r) for r in turn.refresh_log],
        "events": turn.events, "start": turn.start, "end": turn.end,
    }


def _event_ids(turn, used):
    """Card ids the turn's steps name (so the record's `names` covers them)."""
    for event in turn.events:
        used.add(event.get("card", ""))
        for row in (*event.get("minions", ()), *event.get("spells", ())):
            used.add(row["card_id"])
        for row in (*event.get("board", ()), *event.get("hand", ()), *event.get("made", ())):
            used.add(row[1])
        if event.get("target"):
            used.add(event["target"][1])
    for state in (turn.start, turn.end):
        for row in (*state.get("board", ()), *state.get("hand", ())):
            used.add(row["card_id"])
    used.discard("")


def _lobby_types(turns, cards):
    """The single-type minions the shops showed: the lobby's types as far as they were seen (inferred,
    never written by the game; docs/TAVERN_RULES.md 3.6). [] without the card file."""
    kinds = set()
    for turn in turns:
        for shop in turn.taverns:
            for seen in shop:
                info = (cards or {}).get(seen.card_id[:-2] if seen.card_id.endswith("_G") else seen.card_id)
                races = [r for r in getattr(info, "races", ()) if r != "ALL"]
                if len(races) == 1:
                    kinds.add(races[0])
    return sorted(kinds)


def build_record(reader, game, session="", cards=None, odds=None):
    """The record (a dict, ready for json) of one game the reader has read, or None if the reader has
    nothing of it (no story, no fight, no turn). cards: card id -> CardInfo (only for the lobby types).
    odds: (game, combat number) -> {stage: numbers}, the estimates the overlay showed."""
    story = next((s for s in reader.stories if s.number == game), None)
    if story is None:
        return None
    turns = trimmed_turns(story)
    combats = [c for c in reader.combats if c.game == game]
    if not turns and not combats:
        return None
    duos = [d for d in reader.duos if d.game == game]
    stages = [d for d in reader.refined if d.game == game]
    names = _Names(reader)
    entries = []
    for combat in combats:
        entry = asdict(combat)
        entry["duos"] = None
        start = next((d for d in duos if d.number == combat.number), None)
        if start is not None:
            entry["duos"] = {"start": asdict(start),
                             "stages": [asdict(d) for d in stages if d.number == combat.number]}
            for side in (*start.you, *start.opponent):
                _side_ids(side, names.used)
        _side_ids(combat.you, names.used)
        _side_ids(combat.opponent, names.used)
        entry["shown_odds"] = (odds or {}).get((game, combat.number))
        entries.append(entry)
    hero = combats[0].you.hero_card if combats else ""
    mate = None
    if duos:
        first = duos[0]
        mine, other = first.you if first.you_first else first.you[::-1]
        mate = {"label": f"Player{first.you_numbers[1] if first.you_first else first.you_numbers[0]}",
                "role": "teammate", "hero": other.hero_card}
    players = [{"label": "You", "role": "you", "hero": hero}] + ([mate] if mate else [])
    anomalies = [p["card"] for c in combats for p in c.you.player_cards if p["kind"] == V.ANOMALY]
    record = {
        "format": FORMAT, "version": VERSION, "session": session, "game": game,
        "complete": game in reader.finished,
        "mode": "duos" if duos or reader.game_types.get(game) in DUOS_GAME_TYPES else "solo",
        "build": next((c.build for c in combats if c.build), None),
        "hero": hero, "hero_name": names.clean(story.hero, hero),
        "hero_options": [names.clean(n, n) for n in story.hero_options],
        "placement": reader.endings.get(game, 0),
        "lobby_types": _lobby_types(turns, cards), "lobby_types_inferred": True,
        "anomaly": anomalies[0] if anomalies else "",
        "players": players,
        "turns": [_turn_dict(t, names) for t in turns],
        "combats": entries,
        "stream": None,   # the game's every line, compressed (game_stream.py); set when saved
    }
    for turn in turns:
        _event_ids(turn, names.used)
    record["names"] = {i: names.clean(reader.card_names[i], i) for i in sorted(names.used)
                       if reader.card_names.get(i)}
    if BATTLETAG.search(json.dumps(record)):
        raise DataError(f"Game {game}: a BattleTag-like text is in the record; nothing was saved.")
    return record


# --- loading a record back into the objects the log reader makes ---------------------------------
def _side(data):
    data = dict(data)
    for key in ("minions", "hand"):
        data[key] = [LoggedMinion(**m) for m in data[key]]
    return LoggedSide(**data)


def _known(kind, data):
    """Only the fields this app has: a record saved by a newer one may carry more (no new VERSION for those)."""
    return {f.name: data[f.name] for f in fields(kind) if f.name in data}


def _combat(entry):
    return Combat(**{**_known(Combat, entry), "you": _side(entry["you"]), "opponent": _side(entry["opponent"])})


def _duos(data):
    return DuosCombat(**{**_known(DuosCombat, data), "you": tuple(_side(s) for s in data["you"]),
                         "opponent": tuple(_side(s) for s in data["opponent"]),
                         "you_numbers": tuple(data["you_numbers"]),
                         "opponent_numbers": tuple(data["opponent_numbers"])})


def _turn(data):
    mini = lambda rows: [Minion(*row) for row in rows]
    seen = lambda shops: [[Seen(*s) for s in shop] for shop in shops]
    return Turn(data["number"], data["tier"], seen(data["taverns"]), seen(data["tavern_spells"]),
                [Seen(*s) for s in data["bought"]], [Seen(*s) for s in data["sold"]],
                list(data["levelled_to"]), data["refreshes"], mini(data["warband"]), data["opponent"],
                mini(data["opponent_warband"]), [(Minion(*a), Minion(*d), side) for a, d, side in data["attacks"]],
                data["result"], data["damage"], data["combat_number"],
                [Rival(*row) for row in data.get("lobby", ())], data.get("opponent_player", 0),
                [list(r) for r in data.get("refresh_log", ())],
                list(data.get("events", ())), dict(data.get("start") or {}), dict(data.get("end") or {}))


def record_story(record):
    """The game as a GameStory (what the replay tab lists)."""
    return GameStory(record["game"], record["hero_name"], list(record["hero_options"]),
                     [_turn(t) for t in record["turns"]])


@dataclass
class RecordedFight:
    combat: Combat
    turn: Turn | None
    duos: DuosCombat | None     # the latest version, as replay_file.Fight.duos


def record_fights(record):
    """Every fight in the record: (combat, its turn, its Duos fight in the latest version)."""
    turns = {t.combat_number: t for t in (_turn(d) for d in record["turns"]) if t.combat_number}
    fights = []
    for entry in record["combats"]:
        combat, duos = _combat(entry), entry.get("duos")
        latest = _duos((duos["stages"] or [duos["start"]])[-1]) if duos else None
        fights.append(RecordedFight(combat, turns.get(combat.number), latest))
    return fights


# --- the file ------------------------------------------------------------------------------------
def load_record(path):
    """The record in this file. Raises DataError if it can't be read or is not (a version of) ours."""
    try:
        raw = Path(path).read_bytes()
    except OSError as err:
        raise DataError(f"Could not read the saved game {path}: {err}") from err
    return _parse(raw, path)


def read_stories(path):
    """The games in a file the replay tab was given: a record gives its one game."""
    return [record_story(load_record(path))]


def _newer(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get("version", 0) > VERSION
    except (OSError, ValueError, AttributeError):
        return False


def _amount(record):
    """How much a record holds, to compare two of the same game: complete first, then the fights,
    then the finer data (fight-start boards, shown odds), then the turns."""
    fine = sum(len((c.get("duos") or {}).get("stages", ())) + len(c.get("shown_odds") or ())
               for c in record["combats"])
    return (record["complete"], len(record["combats"]), fine, len(record["turns"]))


def _carry_odds(new, old):
    """The shown odds the older record of this game holds and the new one lacks go into the new one."""
    before = {c["number"]: c.get("shown_odds") for c in old["combats"]}
    for entry in new["combats"]:
        if before.get(entry["number"]):
            entry["shown_odds"] = {**before[entry["number"]], **(entry.get("shown_odds") or {})}


LOCK_STALE = 60      # seconds after which a record's lock left by a closed program is taken over
LOCK_WAIT = 5        # seconds a save waits for another copy of the app to finish with the same record
REFUSED_WAIT = 0.5   # seconds a save tries again when the system refuses the lock (the save may be on the window's thread)
DIFFERS = "-differs"   # ending of a new reading kept beside an old record it would have changed


def save_record(record, folder=GAMES_DIR):
    """Write the record, atomically. Returns its path, or None if the file already holds at least as
    much of this game (it is kept as it was). Raises DataError if it can't be written.
    Every write happens under the record's lock (_RecordLock), so two copies of the app (or the overlay
    and the sweep) never write or upgrade one record at the same time."""
    folder = Path(folder)
    target = folder / record_name(record["session"], record["game"])
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as err:
        raise DataError(f"Could not save the game record {target}: {err}.") from err
    with _RecordLock(target):
        return _replace(target, record, folder)


def _replace(target, record, folder):
    """save_record under the record's lock. Every check is made on the bytes read here, and the switch
    happens only if the file still holds them (code-standards "Converting stored data")."""
    try:
        raw = target.read_bytes()
    except FileNotFoundError:
        raw = None
    except OSError as err:   # e.g. held open by another program on Windows
        raise DataError(f"Could not read the saved game {target}: {err}; it is kept as it was and saved on a "
                        f"later try.") from err
    if raw is None:
        _write(target, record)
        return target
    try:
        old = _parse(raw, target)
    except DataError as problem:
        if "version" in str(problem) and _newer(target):
            return None   # saved by a newer program: left alone
        old = None
    if old is None:   # unreadable or an older version: moved aside under a free name, never overwritten
        aside = _free_name(target.with_suffix(".bad"))
        try:
            compat.replace_file(target, aside)
        except OSError as err:
            raise DataError(f"Could not set the unreadable saved game {target} aside: {err}; it is kept as "
                            f"it was.") from err
        try:
            _write(target, record)
        except DataError as err:
            raise DataError(f"{err} The unreadable earlier file is kept as {aside}.") from err
        return target
    if (old["session"], old["game"]) != (record["session"], record["game"]):
        raise DataError(f"{target} holds another game than the one being saved; nothing was saved.")
    _carry_odds(record, old)
    if not record.get("stream") and old.get("stream"):   # e.g. saved by the overlay, which keeps no lines
        record["stream"] = old["stream"]
    older = old["version"] < record["version"]
    if older:   # an upgrade keeps what only the old one knew
        record["lobby_types"] = record["lobby_types"] or old.get("lobby_types", [])
    # A tie in size is rewritten (a better reader may have made the new one); less is never.
    if _amount(record) < _amount(old) or record == old:
        return None
    if not older:
        _write(target, record, before=raw)
        return target
    changed = differences(old, json.loads(json.dumps(record)))   # as saved: tuples become lists
    if changed:   # an upgrade may only add: the new one is kept beside, the old one stays
        _write(folder / f"{target.stem}.v{record['version']}{DIFFERS}", record)
        print(f"{target.name}: not upgraded, the new reading differs at {', '.join(changed[:3])}; "
              f"kept the old record, the new one beside it.", file=sys.stderr)
        return None
    _keep_old_version(target, old["version"], raw)
    _write(target, record, before=raw, check=lambda saved: differences(old, saved))
    return target


def _parse(raw, path):
    """load_record for bytes already read."""
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as err:
        raise DataError(f"Could not read the saved game {path}: {err}") from err
    if not isinstance(record, dict) or record.get("format") != FORMAT:
        raise DataError(f"{path} is not a saved game of this program.")
    if record.get("version") not in READS:
        raise DataError(f"{path} is saved in version {record.get('version')!r}; this program reads versions "
                        f"{', '.join(map(str, READS))}.")
    shape = {"session": str, "game": int, "complete": bool, "turns": list, "combats": list}
    if any(not isinstance(record.get(key), kind) for key, kind in shape.items()):
        raise DataError(f"Could not read the saved game {path}: parts of it are missing.")
    return record


def _free_name(path):
    """path, or path-2, path-3, ... : the first name no file has (under the record's lock)."""
    number = 1
    while (found := path if number == 1 else path.with_name(f"{path.name}-{number}")).exists():
        number += 1
    return found


def _temp_name(target):
    return target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")   # two writers never share one


def _write_temp(temp, data):
    """The bytes in a new file, on the disk (not only in the system's memory) before anything is switched."""
    with open(temp, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _write(target, record, before=None, check=None):
    """Write the record through a temp file that is read back before it replaces `target`.
    before: the bytes `target` must still hold at the switch (else another program changed it: nothing is
    switched). check: saved record -> list of problems; any problem stops the switch."""
    temp = _temp_name(target)
    data = json.dumps(record, separators=(",", ":")).encode("utf-8")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _write_temp(temp, data)
        back = temp.read_bytes()
        problems = ["the file read back is not what was written"] if back != data else []
        if not problems and check is not None:
            problems = check(json.loads(back.decode("utf-8")))
        if not problems and before is not None and target.read_bytes() != before:
            problems = ["another program changed it meanwhile"]
        if problems:
            temp.unlink(missing_ok=True)
            raise DataError(f"The game record {target.name} was not saved ({', '.join(problems[:3])}); "
                            f"the old one is kept as it was.")
        compat.replace_file(temp, target)
    except OSError as err:
        temp.unlink(missing_ok=True)
        raise DataError(f"Could not save the game record {target}: {err}. The old one, if any, is kept "
                        f"as it was.") from err


class _RecordLock:
    """<record>.lock, made only if no other program holds it (exclusive create), holding this holder's own
    mark; only the holder deletes it. Waits up to LOCK_WAIT seconds for another holder, then raises
    DataError (the sweep tries again next time). Refused by the system (Windows, while the other holder is deleting
    it; or a folder that can't be written): only REFUSED_WAIT seconds. A lock older than LOCK_STALE
    seconds was left by a program that stopped, and is taken over (renamed away first, so two programs never both take it over)."""

    def __init__(self, target, wait=None):
        self.path = target.with_name(f"{target.name}.lock")
        self.wait = LOCK_WAIT if wait is None else wait
        self.mark = f"{os.getpid()}.{threading.get_ident()}.{time.time_ns()}".encode()

    def __enter__(self):
        deadline = time.monotonic() + self.wait
        refused_since = None
        while True:
            tried = time.monotonic()
            try:
                if self._make():
                    return self
                if self._take_over_stale():
                    continue
                refused_since = None
            except PermissionError as err:
                refused_since = tried if refused_since is None else refused_since
                if time.monotonic() - refused_since > REFUSED_WAIT:
                    raise DataError(f"Could not save the game record {self.path.stem}: {err}.") from err
            except OSError as err:
                raise DataError(f"Could not save the game record {self.path.stem}: {err}.") from err
            if refused_since is None and time.monotonic() > deadline:
                raise DataError(f"Another copy of the app is saving the game record {self.path.stem}; it was "
                                f"left as it was and is saved on a later try.")
            time.sleep(0.05)

    def _make(self):
        """True when the lock is now this holder's, False when there is one already."""
        try:
            handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        try:
            os.write(handle, self.mark)
        finally:
            os.close(handle)
        return True

    def _take_over_stale(self):
        """True if the lock is gone or was stale and has been moved away (try again). OSError when it can't be."""
        try:
            if time.time() - self.path.stat().st_mtime <= LOCK_STALE:
                return False
            moved = self.path.with_name(f"{self.path.name}.{self.mark.decode()}.stale")
            compat.replace_file(self.path, moved)
            if time.time() - moved.stat().st_mtime <= LOCK_STALE:   # another program's fresh lock: put it back
                try:
                    os.link(moved, self.path)
                except OSError:
                    pass
            moved.unlink(missing_ok=True)
            return True
        except FileNotFoundError:
            return True

    def __exit__(self, *exc):
        try:
            if self.path.read_bytes() == self.mark:   # never another program's lock
                self.path.unlink()
        except OSError:
            pass   # gone already, or unreadable: a stale lock is taken over after LOCK_STALE seconds


def not_upgraded(folder=GAMES_DIR):
    """The new readings kept beside old records they would have changed (names ending -differs)."""
    try:
        return sorted(p for p in Path(folder).iterdir() if p.name.endswith(DIFFERS))
    except OSError:
        return []


def not_upgraded_text(paths, folder):
    """The plain sentence the app shows while such files are there."""
    if not paths:
        return ""
    names = ", ".join(p.name for p in paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")
    return (f"{len(paths)} saved game{'s were' if len(paths) != 1 else ' was'} not upgraded to the new record "
            f"format, because reading the game again gave different values than the saved record holds. The old "
            f"saved games are kept unchanged and still open as before. The new readings are beside them in "
            f"{folder}: {names}.")


# What an upgrade may change in what the older record held (code-standards "Converting stored data never loses
# any": everything else must come back with the same value). New fields are always allowed.
UPGRADE_CHANGES = ("version",)


def differences(old, new, path=""):
    """Where `new` does not hold `old`'s value (paths like "turns[3].bought"); fields only `new` has are fine."""
    if isinstance(old, dict) and isinstance(new, dict):
        found = []
        for key, value in old.items():
            if not path and key in UPGRADE_CHANGES:
                continue
            here = f"{path}.{key}" if path else key
            found += differences(value, new[key], here) if key in new else [here]
        return found
    if isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            return [path]
        return [d for i, (a, b) in enumerate(zip(old, new)) for d in differences(a, b, f"{path}[{i}]")]
    return [] if old == new else [path]


def _keep_old_version(target, version, raw):
    """Before an older-version record is replaced, keep a checked copy of it (raw: its bytes as read) as
    <name>.v<N> (not a .json, so the replay list does not show it twice). A copy of that name holding
    something else is never overwritten: the next free <name>.v<N>-<k> is used. The copy is written to a
    temp file, read back and compared, then renamed (under the record's lock, so no other program takes
    the name meanwhile). Returns the copy's path; raises DataError if it can't be made whole."""
    base = f"{target.stem}.v{version}"
    for number in range(1, 1000):
        kept = target.with_name(base if number == 1 else f"{base}-{number}")
        try:
            if kept.is_file():
                if kept.read_bytes() == raw:
                    return kept   # kept already (e.g. by an upgrade that was cut off before the switch)
                continue
            temp = _temp_name(kept)
            try:
                _write_temp(temp, raw)
                if temp.read_bytes() != raw:
                    raise DataError(f"The copy of the older saved game {target.name} is not whole; it was "
                                    f"not upgraded and is kept as it was.")
                compat.replace_file(temp, kept)
            finally:
                temp.unlink(missing_ok=True)
            if kept.read_bytes() != raw:
                raise DataError(f"The copy of the older saved game {target.name} is not whole; it was not "
                                f"upgraded and is kept as it was.")
            return kept
        except OSError as err:
            raise DataError(f"Could not keep a copy of the older saved game {target}: {err}. It was not "
                            f"upgraded and is kept as it was.") from err
    raise DataError(f"Too many kept copies of the older saved game {target.name}; it was not upgraded.")


@dataclass
class Saved:
    path: Path | None   # None: kept as it was (already held at least as much)
    game: int
    complete: bool
    size: int = 0


def _save(reader, game, session, cards, odds, folder):
    record = build_record(reader, game, session, cards, odds)
    if record is None:
        return None
    if getattr(reader, "streams", None) is not None:   # the game's every line, written before the record
        name = Path(folder) / record_name(session, game)
        record["stream"] = game_stream.save_stream(reader.streams, game, reader.player_names,
                                                   Path(folder) / game_stream.stream_name(name))
    path = save_record(record, folder)
    return Saved(path, game, record["complete"], path.stat().st_size if path else 0)


def convert_log(log, folder=GAMES_DIR, cards=None, session=None):
    """Read one whole log and save a record of every game in it (the finished ones complete, the others
    marked incomplete). Returns the Saved of each game. Raises DataError if the log can't be read."""
    reader = StoryReader(keep_lines=True)
    try:
        with open(log, encoding="utf-8", errors="replace") as lines:
            for line in lines:
                reader.feed(line)
    except OSError as err:
        raise DataError(f"Could not read the game log {log}: {err}") from err
    session = session or session_of(log)
    saved = [_save(reader, s.number, session, cards, None, folder) for s in reader.stories]
    return [s for s in saved if s is not None]


class GameRecorder:
    """Saves records while a log is followed (the overlay calls update() every tick; no thread, no
    window). A finished game is saved at once; a game that never finished when the next one starts, and
    the current one when `final` is true (the log closes), are saved marked incomplete."""

    def __init__(self, session, folder=GAMES_DIR, cards=None, odds=None):
        self.session, self.folder, self.cards, self.odds = session, folder, cards, odds
        self._finished = 0     # entries of reader.finished already handled
        self._games = 1        # games below this number are over
        self.problem = ""      # the last save's error, "" if it went fine
        self.saved = []        # Saved, in order

    def update(self, reader, final=False):
        """Save what is due. Two comparisons when nothing is."""
        if len(reader.finished) == self._finished and reader.games == self._games and not final:
            return []
        due = [(g, True) for g in reader.finished[self._finished:]]
        self._finished = len(reader.finished)
        over = range(self._games, reader.games + (1 if final else 0))
        due += [(g, False) for g in over if g not in reader.finished]
        self._games = reader.games
        done = []
        for game, _ in due:
            try:
                saved = _save(reader, game, self.session, self.cards, self.odds, self.folder)
                self.problem = ""
            except (DataError, OSError) as err:
                self.problem = str(err)
                print(err, file=sys.stderr)
                continue
            if saved is not None:
                done.append(saved)
        self.saved += done
        return done


def main(argv=None, logs=None, folder=GAMES_DIR, cards=None):
    args = list(sys.argv[1:] if argv is None else argv)
    found = list(all_logs() if logs is None else logs)
    try:
        if "--list" in args:
            for path in found:
                print(session_of(path))
            return 0
        choice = next((a for a in args if not a.startswith("--")), None)
        chosen = found if "--all" in args else [choose_log(choice, found)]
        if cards is None:
            from .card_file import load_cards
            cards = load_cards()
        for log in chosen:
            for saved in convert_log(log, folder, cards):
                state = "kept (already held as much)" if saved.path is None else \
                    f"saved {saved.path.name}, {saved.size} bytes"
                print(f"{session_of(log)} game {saved.game} ({'complete' if saved.complete else 'incomplete'}): {state}")
        return 0
    except DataError as problem:
        print(problem, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
