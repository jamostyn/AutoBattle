"""One logged fight with your minions in another order, fought many times: what the best-order search adds up.
Only your own board is rearranged; everything on a minion (stats, keywords, counters, attached cards) moves
with it, and hero power, trinkets, hand and the other boards stay. No window, no thread, no process.
"""

from dataclasses import replace

from .duos import simulate_duos
from .order_search import Tally
from .replay_fight import DuosSetup, simulate


def your_board(setup, mine=0):
    """Your warband in this fight. mine: which of the team's two boards is yours (Duos only)."""
    return setup.team_a[mine] if isinstance(setup, DuosSetup) else setup.warband_a


def marks(setup, mine=0):
    """One value per minion of yours; equal values = minions nothing can tell apart (order_search)."""
    return [(slot.minion, slot.attack, slot.health, None if slot.keywords is None else sorted(slot.keywords),
             slot.values, slot.attached) for slot in your_board(setup, mine).slots]


def rearranged(setup, order, mine=0):
    """The same fight with your minions in this order (positions in the order played). The setup stays as it was."""
    board = your_board(setup, mine)
    moved = replace(board, slots=[board.slots[place] for place in order])
    if isinstance(setup, DuosSetup):
        return replace(setup, team_a=tuple(moved if i == mine else other for i, other in enumerate(setup.team_a)))
    return replace(setup, warband_a=moved)


def fight_order(setup, order, battles, seed, mine=0):
    """Fight this order `battles` times -> Tally."""
    duos = isinstance(setup, DuosSetup)
    stats = (simulate_duos if duos else simulate)(rearranged(setup, order, mine), battles, seed=seed)
    tally = Tally(wins=stats.wins_a, ties=stats.ties, losses=stats.wins_b, errors=stats.errors,
                  capped=getattr(stats, "capped", 0))   # Duos doesn't count these
    for (winner, damage), count in (stats.damage if duos else stats.outcomes).items():
        tally.squares += damage * damage * count
        if winner == "A":
            tally.dealt += damage * count
        elif winner == "B":
            tally.taken += damage * count
    return tally
