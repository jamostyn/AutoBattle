"""Runs one matchup many times and adds up the outcomes."""

import random
from collections import Counter
from dataclasses import dataclass, field

from . import vocabulary as V
from .combat import Battle

DEFAULT_RUNS = 1000  # enough that the win % moves by only ~1-2 points between runs


@dataclass
class Stats:
    runs: int = 0
    wins_a: int = 0
    wins_b: int = 0
    ties: int = 0
    capped: int = 0    # battles where a chain of effects had more than V.MAX_CHAIN_SUMMONS summoning effects (cut)
    damage_a: int = 0  # total damage A dealt across the battles A won
    damage_b: int = 0
    outcomes: Counter = field(default_factory=Counter)  # (winner "A"/"B"/None, damage) -> battles

    def percent(self, count):
        return 100.0 * count / self.runs if self.runs else 0.0

    def average_damage(self, total, wins):
        return total / wins if wins else 0.0

    def seen(self, winner, damage):
        """Did at least one battle end this way (winner "A"/"B"/None for a tie, damage dealt)?"""
        return self.outcomes[(winner, damage if winner else 0)] > 0

    def damage_spread(self, winner):
        """Sorted (damage, battles) pairs over the battles this side won ("A" or "B")."""
        return sorted((damage, count) for (who, damage), count in self.outcomes.items() if who == winner)


def run_many(minions, warband_a, warband_b, runs=DEFAULT_RUNS, seed=None, scripts=None,
             player_cards=None, stop=None):
    """Fight the two warbands `runs` times. The same seed gives the same Stats.
    stop: optional function checked before each battle; True ends early (a
    window closing, a new combat starting). stats.runs counts what ran."""
    rng = random.Random(seed)
    stats = Stats()
    for _ in range(runs):
        if stop is not None and stop():
            break
        result = Battle(minions, warband_a, warband_b, rng=rng, scripts=scripts,
                        player_cards=player_cards).run()
        stats.runs += 1
        stats.capped += result.capped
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
        lines.append(f"  {name} wins: {stats.percent(wins):5.1f}%   "
                     f"average damage when winning: {stats.average_damage(damage, wins):.1f}")
    lines.append(f"  Ties: {stats.percent(stats.ties):5.1f}%")
    if stats.capped:
        lines.append(f"  WARNING: in {stats.capped} of {stats.runs} battles a chain of effects had more than "
                     f"{V.MAX_CHAIN_SUMMONS} summoning effects; the extra were cut, so these odds are not exact.")
    return lines
