"""Runs one matchup many times and adds up the outcomes."""

import random
from collections import Counter
from dataclasses import dataclass, field

from . import odds_text
from . import vocabulary as V
from .combat import Battle

WIDEST = len(">99.99%")   # the Battle tab's percentages line up in a column this wide
DEFAULT_RUNS = 1000  # enough that the win % moves by only ~1-2 points between runs


@dataclass
class Stats:
    runs: int = 0
    wins_a: int = 0
    wins_b: int = 0
    ties: int = 0
    capped: int = 0    # battles where a chain of effects had more than V.MAX_CHAIN_SUMMONS summoning effects (cut)
    errors: int = 0    # battles stopped by a program error (Result.error): counted in runs, not in the odds
    first_error: str = ""
    damage_a: int = 0  # total damage A dealt across the battles A won
    damage_b: int = 0
    outcomes: Counter = field(default_factory=Counter)  # (winner "A"/"B"/None, damage) -> battles

    @property
    def scored(self):
        """Battles that ended normally: the odds are shares of these."""
        return self.runs - self.errors

    def percent(self, count):
        return 100.0 * count / self.scored if self.scored else 0.0

    def percent_text(self, count):
        """``percent`` as it is shown everywhere (odds_text)."""
        return odds_text.percent(count, self.scored)

    def add_error(self, error, count=1):
        self.errors += count
        self.first_error = self.first_error or error

    def seen(self, winner, damage):
        """Did at least one battle end this way (winner "A"/"B"/None for a tie, damage dealt)?"""
        return self.outcomes[(winner, damage if winner else 0)] > 0

    def damage_spread(self, winner):
        """Sorted (damage, battles) pairs over the battles this side won ("A" or "B")."""
        return sorted((damage, count) for (who, damage), count in self.outcomes.items() if who == winner)


def run_many(minions, warband_a, warband_b, runs=DEFAULT_RUNS, seed=None, scripts=None,
             player_cards=None, stop=None, damage_cap=None):
    """Fight the two warbands `runs` times. The same seed gives the same Stats.
    stop: optional function checked before each battle; True ends early (a
    window closing, a new combat starting). stats.runs counts what ran."""
    rng = random.Random(seed)
    stats = Stats()
    for _ in range(runs):
        if stop is not None and stop():
            break
        result = Battle(minions, warband_a, warband_b, rng=rng, scripts=scripts,
                        player_cards=player_cards, damage_cap=damage_cap).run()
        stats.runs += 1
        stats.capped += result.capped
        if result.error:  # never scored as a tie
            stats.add_error(result.error)
            continue
        stats.outcomes[(result.winner, result.damage if result.winner else 0)] += 1
        if result.winner == "A":
            stats.wins_a += 1
            stats.damage_a += result.damage
        elif result.winner == "B":
            stats.wins_b += 1
            stats.damage_b += result.damage
        else:
            stats.ties += 1
    return stats


def summary_lines(stats, name_a, name_b):
    """The result table shown on the Battle tab."""
    rows = [(name_a, stats.wins_a, stats.damage_a), (name_b, stats.wins_b, stats.damage_b)]
    lines = [f"{stats.runs} battles"]
    for name, wins, damage in rows:
        lines.append(f"  {name} wins: {stats.percent_text(wins):>{WIDEST}}   "
                     f"average damage when winning: {odds_text.damage(damage, wins)}")
    lines.append(f"  Ties: {stats.percent_text(stats.ties):>{WIDEST}}")
    if stats.capped:
        lines.append(f"  WARNING: in {stats.capped} of {stats.runs} battles a chain of effects had more than "
                     f"{V.MAX_CHAIN_SUMMONS} summoning effects; the extra were cut, so these odds are not exact.")
    lines += error_lines(stats)
    return lines


def error_mark(stats):
    """Short overlay mark when some battles stopped on a program error ("" when none)."""
    return f" · {stats.errors} program error{'s' if stats.errors != 1 else ''}" if stats.errors else ""


def error_lines(stats):
    """The warning when some battles stopped on a program error (none: [])."""
    if not stats.errors:
        return []
    return [f"  WARNING: {stats.errors} of {stats.runs} battles hit a program error and were not counted "
            f"(first: {stats.first_error}). The odds above cover only the other battles."]
