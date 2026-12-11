"""Any replay file -> its fights. No window, no network.

A replay file is anything in the game's Power.log format: a saved game, an
exported test copy, a file from the inbox, or a raw Power.log. Each fight in it
(a logged combat) is paired with what the log shows really happened: the result,
the damage and the real attack sequence. The pairing key is (game, combat number),
the same one the log reader and the game story both use.

Real games say nothing about odds: they only show what is possible (KNOWLEDGE.md).
"""

from dataclasses import dataclass, field
from pathlib import Path

from .game_record import is_record, load_record, record_fights
from .game_story import attack_lines, read_game
from .models import DataError


@dataclass
class Fight:
    combat: object              # game_log.Combat: both boards as the fight began
    turn: object = None         # game_story.Turn with the real result and attacks; None if the story lacks it
    duos: object = None         # game_log.DuosCombat (its latest refined version) when this was a Duos fight whose
                                # four boards were read

    @property
    def result(self):
        """"won", "lost", "tie", or "" if the log never showed it."""
        return self.turn.result if self.turn else ""

    @property
    def damage(self):
        return self.turn.damage if self.turn else 0

    def label(self):
        turn = self.turn
        head = f"Game {self.combat.game}, turn {turn.number}" if turn else \
            f"Game {self.combat.game}, fight {self.combat.number}"
        versus = f" vs {turn.opponent}" if turn and turn.opponent else ""
        return f"{head}{versus} ({self.result or 'result not seen'})"

    def real_attacks(self, names=None):
        """The real attack sequence as plain lines (empty if the log has none)."""
        return attack_lines(self.turn, names) if self.turn else []


@dataclass
class ReplayFile:
    path: Path
    fights: list = field(default_factory=list)
    names: dict = field(default_factory=dict)   # card id -> name as the log showed them


def read_replay(path):
    """Every fight in the file, in order. Raises DataError if it can't be read. A saved game record
    (game_record.py, a .json file) gives the same fights as the log it was made from."""
    if is_record(path):
        record = load_record(path)
        return ReplayFile(Path(path), [Fight(f.combat, f.turn, f.duos) for f in record_fights(record)],
                          dict(record["names"]))
    try:
        with open(path, encoding="utf-8", errors="replace") as log:
            reader = read_game(log)
    except OSError as problem:
        raise DataError(f"Could not read the game log {path}: {problem}") from problem
    turns = {(story.number, turn.combat_number): turn
             for story in reader.stories if story.turns for turn in story.turns if turn.combat_number}
    # The latest version of each Duos fight: the real fight entities' values where the log showed them.
    duos = {(d.game, d.number): d for d in [*reader.duos, *reader.refined]}
    return ReplayFile(Path(path), [Fight(c, turns.get((c.game, c.number)), duos.get((c.game, c.number)))
                                   for c in reader.combats], reader.card_names)
