"""Duos: a team fights a team, two boards each. No window, no network.

Checked against the owner's first real Duos game (2026-12-10, 13 fights; docs/COMBAT_RULES.md "Duos"):
the chain below, who attacks first, survivors keeping their attack position, the damage rule.
Still unchecked: survivors' start-of-combat effects firing again. Each rule is one
switch in the block below so a real log can correct it in one place.

How a fight goes: each team's first board fights the other team's first board
(one normal Battle). A board that is wiped is replaced by its team's second
board, which fights the enemy minions still standing, damage kept. It ends when
a team has no minions and no board left. The Battle itself (attack order,
effects) is untouched: this module only chains Battles and carries the
survivors from one to the next.

Team A is "you" (its boards A1 = your first, A2 = your second); team B is the
other team (B1, B2).
"""

import random
from collections import Counter
from dataclasses import dataclass, field

from . import odds_text
from . import vocabulary as V
from .auras import refresh_auras
from .combat import Battle
from .models import Warband

# --- The Duos rules: one switch each ------------------------------------------
# Who attacks first in every chained fight: "fuller" = as solo (the fuller board,
# a coin on a tie); "team_a" / "team_b" = that team always (a way to try a choice).
# CHECKED on the real game: in all 38 fights/continuations the fuller board attacked first, a tie went either way.
FIRST_ATTACKER = "fuller"
# Survivors start their attack order again from the left when a new board joins
# (False: the order carries on where it stopped).
# CHECKED: False. The surviving side's next attacker was the one after its last attacker (4 cases).
SURVIVORS_ATTACK_FROM_LEFT = False
# Survivors' "start of combat" effects fire again when the new board joins.
# UNCHECKED: the log does not mark start-of-combat triggers; kept as the guess.
SURVIVORS_START_AGAIN = False
# The most fights chained (2 boards each can need at most 4; the rest is a guard).
MAX_FIGHTS = 6

NO_BOARD = Warband("(no board)")


@dataclass
class DuosResult:
    winner: str | None          # "A", "B", or None (a tie)
    damage: int                 # damage the winning team deals (Battle's own formula, from the last fight)
    wiped: tuple = ()           # boards wiped, in order: "B1", "A1", "B2" ...
    stalled: bool = False       # a tie because the fight could not go on (nobody able to attack)
    log: list = field(default_factory=list)
    error: str = ""             # a fight stopped on a program error (Result.error): not scored

    @property
    def key(self):
        """What counts as one way the fight ended (winner, wiped boards in order, stalled)."""
        return (self.winner, self.wiped, self.stalled)


class DuosFight(Battle):
    """One chained fight: a Battle whose first attacker follows the Duos switch and
    whose survivors may skip start of combat."""

    def __init__(self, *args, quiet=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.quiet = set(quiet)   # id()s of survivors (fighters and player cards) not to start again

    def _first_side(self):
        if FIRST_ATTACKER in ("team_a", "team_b"):
            return 0 if FIRST_ATTACKER == "team_a" else 1
        return super()._first_side()

    def _fire_own_steps(self, trigger, owner, *args, **kwargs):
        if trigger == V.START_OF_COMBAT and id(owner) in self.quiet:
            return
        return super()._fire_own_steps(trigger, owner, *args, **kwargs)

    def _fire_player_steps(self, trigger, player, *args, **kwargs):
        if trigger == V.START_OF_COMBAT and id(player) in self.quiet:
            return
        return super()._fire_player_steps(trigger, player, *args, **kwargs)

    def carry_in(self, index, survivors):
        """Put a team's standing side (a Side kept from the last fight) in as side `index`."""
        if not SURVIVORS_ATTACK_FROM_LEFT:
            survivors.next_idx = min(survivors.next_idx, len(survivors.fighters))
        else:
            survivors.next_idx, survivors.pointer_on_minion, survivors.pointer_emptied = 0, False, False
        self.sides[index] = survivors
        refresh_auras(survivors)
        if not SURVIVORS_START_AGAIN:
            self.quiet |= {id(x) for x in (*survivors.fighters, *survivors.players)}


class _Team:
    """One team across the chained fights."""

    def __init__(self, label, warbands):
        self.label = label
        self.queue = [(f"{label}{n}", wb) for n, wb in enumerate(warbands, 1)]
        self.side = None      # its standing Side (survivors), or None when a board must come in
        self.name = None      # the name of the board now fighting

    @property
    def out(self):
        return self.side is None and not self.queue

    def enter(self):
        """The warband this team sends into the next fight (a standing side needs none)."""
        if self.side is not None:
            return NO_BOARD
        if not self.queue:
            return NO_BOARD
        self.name, warband = self.queue.pop(0)
        return warband

    def after(self, side, wiped):
        """Keep the side if minions are left; otherwise the board is wiped."""
        if side.fighters:
            self.side = side
            return
        if self.name:
            wiped.append(self.name)
        self.side, self.name = None, None


def run_duos(minions, team_a, team_b, rng=None, scripts=None, player_cards=None, keep_log=False,
             damage_cap=None):
    """Fight team A (two Warbands, first board first) against team B (same).
    Returns a DuosResult. The same rng seed gives the same result."""
    rng = rng or random.Random()
    teams = [_Team("A", team_a), _Team("B", team_b)]
    wiped, log, result = [], [], None
    for _ in range(MAX_FIGHTS):
        fight = DuosFight(minions, teams[0].enter(), teams[1].enter(), rng=rng, keep_log=keep_log,
                          scripts=scripts, player_cards=player_cards, damage_cap=damage_cap)
        for index, team in enumerate(teams):
            if team.side is not None:
                fight.carry_in(index, team.side)
        result = fight.run()
        log += fight.log
        if result.error:  # never scored as a tie
            return DuosResult(None, 0, tuple(wiped), log=log, error=result.error)
        for index, team in enumerate(teams):
            team.after(fight.sides[index], wiped)
        mine, theirs = teams
        if mine.out and theirs.out:
            return DuosResult(None, 0, tuple(wiped), log=log)
        if result.winner is None and mine.side and theirs.side:
            return DuosResult(None, 0, tuple(wiped), stalled=True, log=log)  # nobody can attack: a tie
        for team, other in ((mine, theirs), (theirs, mine)):
            if team.out and other.side is not None:
                return DuosResult(other.label, result.damage if result.winner == other.label else 0,
                                  tuple(wiped), log=log)
    return DuosResult(None, 0, tuple(wiped), stalled=True, log=log)


@dataclass
class DuosStats:
    runs: int = 0
    wins_a: int = 0
    wins_b: int = 0
    ties: int = 0
    outcomes: Counter = field(default_factory=Counter)   # DuosResult.key -> runs
    damage: Counter = field(default_factory=Counter)     # (winner, damage) -> runs
    errors: int = 0       # fights stopped on a program error: counted in runs, not in the odds
    first_error: str = ""

    @property
    def scored(self):
        return self.runs - self.errors

    def percent(self, count):
        return 100.0 * count / self.scored if self.scored else 0.0

    def percent_text(self, count):
        """``percent`` as it is shown everywhere (odds_text)."""
        return odds_text.percent(count, self.scored)

    def add_error(self, error, count=1):
        self.errors += count
        self.first_error = self.first_error or error

    def add(self, result):
        self.runs += 1
        if result.error:
            self.add_error(result.error)
            return
        self.outcomes[result.key] += 1
        if result.winner:
            self.damage[(result.winner, result.damage)] += 1
        if result.winner == "A":
            self.wins_a += 1
        elif result.winner == "B":
            self.wins_b += 1
        else:
            self.ties += 1

    def merge(self, other):
        for name in ("runs", "wins_a", "wins_b", "ties"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        if other.errors:
            self.add_error(other.first_error, other.errors)
        self.outcomes.update(other.outcomes)
        self.damage.update(other.damage)

    def damage_spread(self, winner):
        """Sorted (damage, runs) pairs over the runs this team won."""
        return sorted((dmg, n) for (who, dmg), n in self.damage.items() if who == winner)

    def seen(self, winner, damage):
        return self.damage[(winner, damage)] > 0 if winner else self.ties > 0


def _in_order(boards, known, rng):
    """A team's two boards in the order they enter. Order known (from the log): as given.
    Unknown: either order, equally likely, drawn fresh each run (so the odds weigh both equally)."""
    if known or len(boards) < 2 or rng.random() < 0.5:
        return boards
    return tuple(reversed(boards))


def simulate_duos(setup, runs, seed=None, stop=None):
    """Fight the four boards `runs` times. The same seed gives the same DuosStats.
    setup.order_known_a / _b: whether the log showed which teammate's board enters first for
    that team; where it did not, each run draws the order 50/50."""
    rng, stats = random.Random(seed), DuosStats()
    for _ in range(runs):
        if stop is not None and stop():
            break
        team_a = _in_order(setup.team_a, getattr(setup, "order_known_a", True), rng)
        team_b = _in_order(setup.team_b, getattr(setup, "order_known_b", True), rng)
        stats.add(run_duos(setup.minions, team_a, team_b, rng=rng, **setup.options()))
    return stats


