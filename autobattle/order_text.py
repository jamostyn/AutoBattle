"""The words of the "Best order" window: what one order changes, its numbers, the progress line and the notes.
Plain text from order_search's results; no window."""

from . import odds_text
from .order_search import CHANCE_ERROR

TITLE = "Best order for this fight"
EARLY = "First look: the list and its numbers will change."
FIXED_NOTE = ("Hindsight: this uses the opponent's board, which you didn't know when you chose. All numbers are the "
              "simulator's own. Stats a minion got from its place before the fight (at the end of your turn) stay on "
              "it when it moves.")
DUOS_NOTE = "Duos: only your own board is rearranged; the numbers are your team's."
ROUGH_SHOWN = 6     # card names listed in a note; the rest are counted


def ordinal(number):
    ending = "th" if number % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number:,}{ending}"


def moved(order):
    """The places (in the new order) of the fewest minions to pick up to get there from the order played: all
    that don't belong to the longest run already in its old left-to-right sequence."""
    best = []    # best[i]: the longest kept run ending at place i
    for place, old in enumerate(order):
        before = max((run for run in best if order[run[-1]] < old), key=len, default=[])
        best.append([*before, place])
    kept = max(best, key=len, default=[])
    return [place for place in range(len(order)) if place not in kept]


def cell_note(order, place):
    """Under a minion: where it stood in the order played, said in words when it is one to move."""
    old = ordinal(order[place] + 1)
    return f"from {old}" if place in moved(order) else old


def place_text(rows, row):
    """"1" for an order on its own place, "1-6" when it shares it, "" while nothing is settled."""
    if not row.place:
        return ""
    sharing = sum(other.place == row.place for other in rows)
    return f"{row.place}-{row.place + sharing - 1}" if sharing > 1 else str(row.place)


def number_texts(row, played):
    """(win, tie, loss, damage, against the order played), two lines each. The "±" is the chance error: 95 of
    100 such ranges hold the simulator's true number."""
    tally = row.tally
    if not tally.battles:
        return ("",) * 5
    shares = tuple(f"{odds_text.percent(count, tally.battles)}\n±{odds_text.points(CHANCE_ERROR * tally.win_error(count))}"
                   for count in (tally.wins, tally.ties, tally.losses))
    damage = f"{odds_text.damage(tally.dealt, tally.battles)} dealt\n{odds_text.damage(tally.taken, tally.battles)} taken"
    if row.order == played.order or not played.tally.battles:
        return (*shares, damage, "")
    wins = tally.per_battle(tally.wins) - played.tally.per_battle(played.tally.wins)
    return (*shares, damage, f"win {odds_text.points(wins, signed=True)}\n"
                             f"dmg {odds_text.change(tally.margin - played.tally.margin)}")


def played_text(view):
    """The order played among all orders."""
    if not view.finished or view.no_difference:
        return ""
    if view.played_best:
        return "as good as the best one listed"
    return f"about {ordinal(view.played_rank)} of {view.orders:,}"


IDLE = "Best order: after the first fight"
WORKING = "Best order: working…"
FAILED = "Best order: could not be worked out"
ALREADY_BEST = "Best order: you already played it"
NO_MATTER = "Best order: no order wins more often (simulated)"
COPY_MARK = "▲"      # on the copy of a minion that is stronger (or has extra effects) where several stand
MOVED_MARK = "↔ "     # in front of a minion that is not where it stood in the order played


def better_line(gain):
    return f"Best order: {gain} (simulated)"


def gain_text(best, played):
    """How much better the best order's fresh battles went than the order played's: the win chance in percentage
    points ("+4.23 pts win chance"); with no difference in win chance, the damage margin instead."""
    wins = best.tally.per_battle(best.tally.wins) - played.tally.per_battle(played.tally.wins)
    if abs(wins) >= 0.0005:
        return f"{odds_text.points(wins, signed=True)} pts win chance"
    return f"{odds_text.change(best.tally.margin - played.tally.margin)} damage"


def progress_text(view, seconds):
    """seconds: how long the search has run."""
    if view.finished:
        return f"Done: {view.done:,} battles, {view.orders:,} different order{'s' if view.orders != 1 else ''}."
    what = f"Comparing {view.orders:,} different orders" if view.choosing else "Fresh battles for the orders listed"
    left = ""
    if view.done and seconds >= 3:   # sooner, the guess jumps about
        wait = seconds * (view.planned - view.done) / view.done
        left = f", about {wait:.0f} s left" if wait < 90 else f", about {wait / 60:.0f} min left"
    return f"{what}: {view.done:,} of {view.planned:,} battles{left}"


def verdict(view, stopped=False):
    """One or two sentences over the list: how far to trust it."""
    if not view.rows:
        return "Stopped before there was anything to show." if stopped else EARLY
    if not view.fresh:
        return ("Stopped early. This is only a first look: these orders were picked because their battles went well, so "
                "their numbers are too good.") if stopped else EARLY
    parts = ["Stopped early, so these numbers come from fewer battles."] if stopped else \
        [] if view.finished else [EARLY]
    if view.orders == 1:
        return " ".join([*parts, "There is only one order of these minions."])
    if view.no_difference:
        return " ".join([*parts, "The order makes no measurable difference in this fight."])
    top = sum(row.place == 1 for row in view.rows)
    if top > 1:
        parts.append(f"The first {top} can't be told apart: any of them is as good a choice.")
    if view.others_as_good:
        count = view.others_as_good
        parts.append(f"About {count:,} order{'s' if count != 1 else ''} not listed may do just as well.")
    if view.played_best:
        parts.append("The order you played is as good as the best one listed.")
    return " ".join(parts)


def notes(view, rough=(), duos=False):
    """Everything that limits the answer, one line each."""
    lines = []
    errors = sum(row.tally.errors for row in view.rows)
    capped = sum(row.tally.capped for row in view.rows)
    if errors:
        lines.append(f"WARNING: {errors:,} battles of the orders listed hit a program error and were not counted.")
    if capped:
        lines.append(f"WARNING: in {capped:,} battles of the orders listed a very long chain of summons was cut, so the "
                     "numbers are not exact.")
    if rough:
        more = len(rough) - ROUGH_SHOWN
        lines.append("Not fully in the simulator, so the answer can be off: " + ", ".join(rough[:ROUGH_SHOWN])
                     + (f" and {more} more" if more > 0 else "") + ".")
    if duos:
        lines.append(DUOS_NOTE)
    return [*lines, FIXED_NOTE]
