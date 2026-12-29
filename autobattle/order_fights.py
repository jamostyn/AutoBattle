"""One logged fight with your minions in another order, fought many times: what the best-order search adds up.
Only your own board is rearranged; everything on a minion (stats, keywords, counters, attached cards) moves
with it, and hero power, trinkets, hand and the other boards stay. A PanelSetup is the same board of yours against
several opponents' boards. No window, no thread, no process.
"""

import random
from dataclasses import dataclass, field, replace

from .duos import simulate_duos
from .order_search import Tally
from .replay_fight import DuosSetup, simulate


@dataclass
class PanelSetup:
    """Your warband against several boards: one FightSetup per board, all with the same warband of yours. The
    scripts are kept once, here (order_crew sends a setup without them). Made by `panel`."""
    fights: tuple
    scripts: dict = field(default_factory=dict)


class EachBoard(PanelSetup):
    """The same, with the boards told apart: what is fought as an "order" is then (which board, order)."""


def panel(fights, kind=PanelSetup):
    """These FightSetups as one PanelSetup (or EachBoard)."""
    fights = list(fights)
    scripts = {name: script for fight in fights for name, script in fight.scripts.items()}
    return kind(tuple(replace(fight, scripts={}) for fight in fights), scripts)


def your_board(setup, mine=0):
    """Your warband in this fight. mine: which of the team's two boards is yours (Duos only)."""
    if isinstance(setup, PanelSetup):
        return your_board(setup.fights[0])
    return setup.team_a[mine] if isinstance(setup, DuosSetup) else setup.warband_a


def marks(setup, mine=0):
    """One value per minion of yours; equal values = minions nothing can tell apart (order_search)."""
    return [(slot.minion, slot.attack, slot.health, None if slot.keywords is None else sorted(slot.keywords),
             slot.values, slot.attached) for slot in your_board(setup, mine).slots]


def rearranged(setup, order, mine=0):
    """The same fight with your minions in this order (positions in the order played). The setup stays as it was."""
    if isinstance(setup, PanelSetup):
        return replace(setup, fights=tuple(rearranged(fight, order) for fight in setup.fights))
    board = your_board(setup, mine)
    moved = replace(board, slots=[board.slots[place] for place in order])
    if isinstance(setup, DuosSetup):
        return replace(setup, team_a=tuple(moved if i == mine else other for i, other in enumerate(setup.team_a)))
    return replace(setup, warband_a=moved)


def fight_order(setup, order, battles, seed, mine=0):
    """Fight this order `battles` times -> Tally. Against several boards the battles are dealt round and round, from
    a board the seed picks, so each board gets as many (within one) and none is favoured when they don't divide."""
    if isinstance(setup, EachBoard):
        board, order = order
        return fight_order(replace(setup.fights[board], scripts=setup.scripts), order, battles, seed)
    if isinstance(setup, PanelSetup):
        return _panel_order(setup, order, battles, random.Random(seed))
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


def _panel_order(setup, order, battles, rng):
    boards, total = len(setup.fights), Tally()
    start = rng.randrange(boards)
    for turn in range(min(boards, battles)):
        fight = replace(setup.fights[(start + turn) % boards], scripts=setup.scripts)
        share = (battles - turn + boards - 1) // boards
        total.add(fight_order(fight, order, share, rng.getrandbits(48)))
    return total
