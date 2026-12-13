"""Plain-text lines for Duos odds (the numbers come from duos.simulate_duos). No window.

Team A is you (boards A1 = your first, A2 = your second), team B the other team.
A "way it ends" is who wins plus which boards were wiped, in order (duos.py).
The chain, first attacker, survivors' attack position and damage were checked on a real Duos
game (docs/COMBAT_RULES.md "Duos"); survivors' start of combat is still a guess, so the long
lines say so. These are the simulator's own numbers (KNOWLEDGE.md): a real game
only shows what is possible, never whether the odds are right.
"""

from .replay_fight import SPREAD_SHOWN
from .simulate import WIDEST, error_lines, error_mark

UNCHECKED = "survivors' start-of-combat effects are a guess; the rest was checked on one real Duos game."
BOARD_WORDS = {"A1": "your first board", "A2": "your second board",
               "B1": "their first board", "B2": "their second board"}
SHOWN_ENDINGS = 6   # ways to end listed in one short line


def describe(key):
    """A plain sentence for one way the fight ends, from your side."""
    winner, wiped, stalled = key
    if winner is None:
        return "Tie: nobody can attack any more" if stalled else "Tie: both teams run out of minions together"
    mine, theirs = ("A", "B") if winner == "A" else ("B", "A")
    who = "You win" if winner == "A" else "They win"
    lost = [w for w in wiped if w[0] == mine]
    word = BOARD_WORDS.__getitem__
    if not lost:
        return f"{who}: {word(mine + '1')} wins both"
    if wiped and wiped[-1][0] == theirs and len(lost) == 1:
        return f"{who}: {word(lost[0])} loses, {word(mine + '2')} finishes"
    return f"{who}: boards wiped in order: " + ", ".join(word(w) for w in wiped)


def endings(stats):
    """(sentence, runs) per way the fight ended, most common first."""
    return sorted(((describe(key), n) for key, n in stats.outcomes.items()), key=lambda pair: -pair[1])


def short_line(stats):
    """The overlay's text for a Duos fight (after "vs <hero>: "): team odds and the 2 most common
    ways it ends; kept short so it wraps to about 3 rows."""
    head = (f"Duos you win {stats.percent_text(stats.wins_a)} · tie {stats.percent_text(stats.ties)} · "
            f"they win {stats.percent_text(stats.wins_b)}{error_mark(stats)} · {stats.runs} runs")
    top = [f"{text} {stats.percent_text(n)}" for text, n in endings(stats)[:2]]
    return head + (" · " + "; ".join(top) if top else "")


def outcome_lines(stats):
    """The result of many Duos fights as text (replay viewer, command line)."""
    lines = [f"Simulator odds for the team fight ({UNCHECKED})", f"{stats.runs} fights",
             f"  You win: {stats.percent_text(stats.wins_a)}   They win: {stats.percent_text(stats.wins_b)}"
             f"   Tie: {stats.percent_text(stats.ties)}", "  Ways it ends:"]
    lines += [f"    {stats.percent_text(n):>{WIDEST}}  {text}" for text, n in endings(stats)]
    lines += error_lines(stats)
    for winner, who in (("A", "you win"), ("B", "they win")):
        spread = sorted(stats.damage_spread(winner), key=lambda pair: -pair[1])[:SPREAD_SHOWN]
        if spread:
            lines.append(f"  Damage when {who}: " + ", ".join(f"{d} ({n} of {stats.runs})"
                                                               for d, n in sorted(spread)))
    return lines
