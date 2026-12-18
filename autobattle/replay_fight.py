"""One logged fight, ready to watch or to fight many times. No window, no network.

`setup_fight` builds both warbands of a fight the way the import does (the same
card matching and effect catalog), in a library that is never saved. `play`
records one battle step by step (battle_capture); `simulate` fights it many times.
Side A is you, side B the opponent (as live.odds).

Simulated odds are the simulator's own numbers. A real game cannot confirm them,
only show whether its result was possible (KNOWLEDGE.md).
"""

from dataclasses import dataclass, field
from pathlib import Path

import random

from .battle_capture import arrow, record
from .combat import Battle
from .card_file import plain_text
from .game_log import Combat
from .library import Library
from .live import prepare, warbands_for
from .log_stats import patched
from .simulate import run_many, summary_lines

SPREAD_SHOWN = 6   # damage values listed per side
WINNER = {"won": "A", "lost": "B", "tie": None}


class ScratchLibrary(Library):
    """A library that lives in memory only: matching cards saves it, and this
    never writes anything."""

    def __init__(self):
        super().__init__(Path("(not saved)"))

    def save(self):
        pass


@dataclass
class FightSetup:
    minions: dict
    warband_a: object
    warband_b: object
    scripts: dict = field(default_factory=dict)
    player_cards: dict = field(default_factory=dict)
    card_ids: dict = field(default_factory=dict)   # minion name -> game card id (for pictures and text)
    notes: list = field(default_factory=list)      # cards whose base stats were taken from the log (log_stats)
    damage_cap: int | None = None                  # the most damage this fight can deal (Combat.damage_cap)

    def options(self):
        return {"scripts": self.scripts, "player_cards": self.player_cards, "damage_cap": self.damage_cap}


def card_ids_by_name(library, cards):
    """Minion name -> card id; a normal card is preferred over its golden copy."""
    found = {}
    for card_id, name in library.card_ids.items():
        golden = bool(cards.get(card_id) and cards[card_id].golden)
        if name not in found or (found[name][1] and not golden):
            found[name] = (card_id, golden)
    return {name: card_id for name, (card_id, _) in found.items()}


def setup_fight(combat, cards, catalog, names=None):
    """Both boards of this logged fight as warbands. Raises DataError if a game card can't be matched."""
    library = ScratchLibrary()
    prepare(combat, library, cards, catalog)
    you, opponent = warbands_for(combat, library, names)
    minions, notes = patched(library.minions, library.card_ids, getattr(combat, "base_stats", {}), cards)
    return FightSetup(minions, you, opponent, library.scripts, library.player_cards,
                      card_ids_by_name(library, cards), notes, getattr(combat, "damage_cap", None))


@dataclass
class DuosSetup:
    """The four boards of a logged Duos fight (team A = you, boards first board first)."""
    minions: dict
    team_a: tuple
    team_b: tuple
    scripts: dict = field(default_factory=dict)
    player_cards: dict = field(default_factory=dict)
    card_ids: dict = field(default_factory=dict)
    # False: the log did not show which board of that team enters first; the odds weigh both orders equally.
    order_known_a: bool = False
    order_known_b: bool = False
    notes: list = field(default_factory=list)      # as FightSetup.notes
    damage_cap: int | None = None                  # as FightSetup.damage_cap

    def options(self):
        return {"scripts": self.scripts, "player_cards": self.player_cards, "damage_cap": self.damage_cap}


def setup_duos(duos, cards, catalog, names=None):
    """The four boards of a logged Duos fight (game_log.DuosCombat) as warbands, in a library
    that is never saved. Raises DataError if a game card can't be matched.
    Rules for fighting them: duos.py (unchecked against a real Duos log)."""
    library = ScratchLibrary()
    pairs = [Combat(duos.game, duos.number, duos.time, duos.you[i], duos.opponent[i], duos.build)
             for i in (0, 1)]
    for pair in pairs:
        prepare(pair, library, cards, catalog)
    first, second = (warbands_for(pair, library, names) for pair in pairs)
    minions, notes = patched(library.minions, library.card_ids, getattr(duos, "base_stats", {}), cards)
    return DuosSetup(minions, (first[0], second[0]), (first[1], second[1]), library.scripts,
                     library.player_cards, card_ids_by_name(library, cards),
                     getattr(duos, "order_known_you", False), getattr(duos, "order_known_opponent", False), notes,
                     getattr(duos, "damage_cap", None))


def play(setup, seed):
    """One recorded battle: (start boards, steps, end boards, Result)."""
    return record(setup.minions, setup.warband_a, setup.warband_b, seed, **setup.options())


@dataclass
class Frame:
    """What the board shows at one position of a recorded battle."""
    boards: tuple               # (side A cards, side B cards)
    roles: dict                 # card ident -> role (battle_capture)
    text: str
    arrow: tuple | None         # ((side, position) attacker, (side, position) target)
    number: int                 # 0 = the start, then each step, then the result
    total: int                  # the last number


def frame_at(recording, number):
    """Position `number` (clamped) of a recording from play(): 0 is the start
    board, 1..n the steps, n + 1 the end board with the result."""
    start, steps, end, result = recording
    last = len(steps) + 1
    number = max(0, min(number, last))
    if number == 0:
        return Frame(start, {}, "Start of the fight", None, 0, last)
    if number == last:
        who = {"A": "Warband A (you)", "B": "Warband B (opponent)"}.get(result.winner)
        text = (f"Stopped on a program error ({result.error}); not a tie" if result.error
                else f"{who} wins and deals {result.damage} damage" if who else "Tie")
        return Frame(end, {}, text, None, number, last)
    step = steps[number - 1]
    return Frame(step.boards, step.roles, step.text, arrow(step), number, last)


OUTCOMES = {"win": "A", "loss": "B", "tie": None}   # what the viewer's "Find" offers -> Result.winner
FIND_TRIES = 3000                                   # battles tried before saying the outcome never came up


def find_outcome(setup, outcome, tries=FIND_TRIES, seed=None, stop=None):
    """(recording, battles tried) of one battle of this fight that ended as asked ("win", "loss" or "tie", from
    your side), or (None, battles tried) when none of `tries` random battles did: then it is very unlikely or
    impossible, and the caller says so plainly. Battles stopped on a program error never count as a tie."""
    wanted, rng = OUTCOMES[outcome], random.Random(seed)
    tried = 0
    while tried < tries and not (stop is not None and stop()):
        tried += 1
        pick = rng.randrange(1 << 30)
        result = Battle(setup.minions, setup.warband_a, setup.warband_b, rng=random.Random(pick), **setup.options()).run()
        if result.error or result.winner != wanted:
            continue
        recording = play(setup, pick)
        if recording[3].winner == wanted and not recording[3].error:   # played again with the same seed: same ending
            return recording, tried
    return None, tried


def attack_steps(recording):
    """(position, text) of every attack in a recording: the simulated attack list."""
    return [(i, step.text) for i, step in enumerate(recording[1], 1) if step.kind == "attack"]


def simulate(setup, runs, seed=None, stop=None):
    return run_many(setup.minions, setup.warband_a, setup.warband_b, runs, seed=seed, stop=stop,
                    **setup.options())


def card_lines(name, setup, cards):
    """Plain lines about one minion for a details pane: name, tier and stats from the
    card file if it has the card, and its rules text. Just the name when nothing is known."""
    info = cards.get(setup.card_ids.get(name, ""))
    if info is None:
        return [name]
    stats = f"tier {info.tier}, {info.attack}/{info.health}" if info.tier else f"{info.attack}/{info.health}"
    text = plain_text(info.text)
    return [f"{name} ({stats})", *([text] if text else [])]


def outcome_lines(stats, real=None):
    """The result of many battles as text. real: a Fight, to say whether what really
    happened came up at least once. This is not a test of the odds."""
    lines = ["Simulator odds (the simulator's own numbers; not checked against real games)",
             *summary_lines(stats, "You", "Opponent")]
    for winner, who in (("A", "you"), ("B", "the opponent")):
        spread = sorted(stats.damage_spread(winner), key=lambda pair: -pair[1])[:SPREAD_SHOWN]
        if spread:
            lines.append(f"  Damage when {who} win{'s' if who != 'you' else ''}: " + ", ".join(
                f"{damage} ({count} of {stats.runs})" for damage, count in sorted(spread)))
    if real is not None and real.result in WINNER:
        seen = stats.seen(WINNER[real.result], real.damage)
        what = f"you {real.result}" + (f", {real.damage} damage" if real.result != "tie" else "")
        lines += ["", f"Real game: {what}. "
                  + ("Possible in the simulator." if seen else f"NOT SEEN in {stats.runs} runs."),
                  "(One real game only shows what is possible, not whether the odds are right.)"]
    return lines
