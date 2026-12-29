"""Which left-to-right orders of your minions do best in one fight? The search itself: which orders there
are, how many battles each gets, which are dropped, and how sure the answer is. No battles, window, thread
or process in here: the caller passes `fight`, which fights what it is asked (order_crew.py), so tests can
pass one whose true answer is known.

Picking the best of 5,040 noisy results flatters the winners, so:
- every order gets a few battles, and only the promising ones get more, round by round;
- an order is judged by its own battles AND by how orders like it did (order_model.py), else luck in the
  first few battles would decide who is dropped;
- the ten that are left, and the order really played, then fight fresh battles. Only those are shown as the
  result: they had no part in the choosing;
- orders whose fresh results differ by no more than chance share one place.

What "better" means: the higher win chance; between orders that win equally often, more damage dealt and
less taken on average.
"""

import random
from dataclasses import dataclass, field, replace
from itertools import permutations
from math import erf, sqrt

from .order_model import fit, piece_count

SHOWN = 10             # orders in the answer
CHOOSING = 50_000      # battles spent on choosing the ten. Measured on 120 made-up truths shaped like a real
                       # fight (5,040 orders): the very best order is listed 109 times, 74 without the forecast
LEAST_CHOOSING = 25_000   # never fewer, however slow the battles are (20,000: listed 72 of 120 times)
ROUNDS = 5             # ... shared equally between this many rounds, each with fewer orders
FRESH = 3_000          # fresh battles for each order shown: a win chance near 50% is then good to about 1.8 points
FRESH_STEPS = 3        # ... in this many goes, so the first fresh numbers show early
LEAST_FRESH = 1_000    # never fewer, however slow the battles are (about 3 points)
LAST_ROUND = 20        # orders still in the last choosing round
PIECE = 50             # battles per job at most, so stopping and progress never wait long
DAMAGE_WEIGHT = 0.0005 # one point of hero damage while choosing, in win chance: 20 points of damage count like 1%
                       # of win chance, so damage decides only between orders that win equally often
SURE = 3.16            # standard errors between two orders before one is called better. The best and the worst of
                       # ten equal orders look far apart by luck: with this, 1 list in 20 of equal orders claims
                       # a difference (measured; with the usual 2.6 it was 1 in 5)
SAME_WINS = 0.01       # win chances surely within 1 point of each other count as equal: then damage decides
CHANCE_ERROR = 1.96    # standard errors in the "±" shown (95 of 100 such ranges hold the true number)
ENOUGH_ROWS = 2        # orders per fitted number below which the average of all orders stands in for the forecast
LEAST_SPREAD = 1e-12   # keeps the sums going when every battle ended the same way
HAIR = 1e-5            # scores closer than this (0.001% of win chance) are the same score


# --- Results ------------------------------------------------------------------------------
@dataclass
class Tally:
    """Added-up results of one order. Battles stopped by a program error are counted apart, never as a tie."""
    wins: int = 0
    ties: int = 0
    losses: int = 0
    dealt: int = 0          # damage to the opponent over all battles
    taken: int = 0          # damage to you
    squares: int = 0        # the damage of each battle squared, added up
    errors: int = 0
    capped: int = 0         # battles where a chain of summons was cut (simulate.Stats.capped): not exact

    TIE = 0                         # what a tie is worth, as a part of a win (no annotation: the same for every order)
    DAMAGE_COUNTS = DAMAGE_WEIGHT   # what one point of hero damage is worth

    @property
    def battles(self):
        return self.wins + self.ties + self.losses

    def add(self, other):
        for name in self.__dataclass_fields__:
            setattr(self, name, getattr(self, name) + getattr(other, name))

    def per_battle(self, amount):
        return amount / self.battles if self.battles else 0.0

    @property
    def won(self):
        """The battles won, with ties at what they are worth."""
        return self.wins + self.TIE * self.ties

    @property
    def score(self):
        """Average of (won + DAMAGE_COUNTS x damage dealt less taken): the one number the choosing uses."""
        return self.per_battle(self.won + self.DAMAGE_COUNTS * (self.dealt - self.taken))

    def score_spread(self):
        """Sum of squared distances of each battle's score from their average."""
        raw = self.wins + 2 * self.DAMAGE_COUNTS * self.dealt + self.DAMAGE_COUNTS ** 2 * self.squares \
            + self.TIE ** 2 * self.ties
        return max(raw - self.battles * self.score ** 2, 0.0)

    def win_error(self, count=None):
        """Standard error of the win chance (or of another count's share). One battle of each kind is added
        first, so 100% of few battles isn't taken as certain."""
        share = ((self.won if count is None else count) + 1) / (self.battles + 2)
        ties = 0 if count is not None else self.TIE * (1 - self.TIE) * self.ties / (self.battles + 2)
        return sqrt((share * (1 - share) - ties) / max(self.battles, 1))   # half a win varies less than win or loss

    @property
    def margin(self):
        """Average damage dealt less damage taken."""
        return self.per_battle(self.dealt - self.taken)

    def margin_error(self):
        return sqrt(max(self.per_battle(self.squares) - self.margin ** 2, 0.0) / max(self.battles, 1))

    def score_error(self):
        """Standard error of the score."""
        return sqrt(self.score_spread()) / max(self.battles, 1)


class HalfTally(Tally):
    """Results where a tie is half a win and damage doesn't count: the score is (wins + half the ties) / battles."""
    TIE = 0.5
    DAMAGE_COUNTS = 0


@dataclass
class Row:
    order: tuple            # positions in the order played (0 = its leftmost), left to right
    tally: Tally
    place: int = 0          # 1 = best; orders that can't be told apart share a place (0: not settled yet)


@dataclass
class View:
    """What is known at one moment of the search."""
    done: int                                    # battles fought
    planned: int
    orders: int                                  # how many different orders there are
    rows: list = field(default_factory=list)     # the best ones so far, best first
    played: Row | None = None                    # the order really played
    choosing: bool = True   # still choosing which orders to list; False: fighting the fresh battles
    fresh: bool = False     # the numbers come only from battles that had no part in the choosing
    finished: bool = False
    played_best: bool = False     # the order played can't be told apart from the best one listed
    played_rank: int = 0    # about which place the played order has among all orders (finished only)
    others_as_good: int = 0 # about how many orders that are not shown do as well as the best one shown
    no_difference: bool = False   # as far as these battles can tell, the order doesn't matter in this fight
    average: Tally | None = None  # all orders together, each with the same number of battles (finished only)
    forecast: dict = field(default_factory=dict)   # order -> best guess of its score, for every order (finished only)


# --- The orders -----------------------------------------------------------------------------
def different_orders(marks):
    """Every order that looks different, as tuples of positions; the order played comes first. marks: one
    value per minion; two minions with equal marks are identical, so swapping them is not another order."""
    marks = [marks.index(mark) for mark in marks]   # each minion -> the first one just like it
    seen, orders = set(), []
    for order in permutations(range(len(marks))):
        looks = tuple(marks[i] for i in order)
        if looks not in seen:
            seen.add(looks)
            orders.append(order)
    return orders


def choosing_plan(orders, battles=CHOOSING):
    """[(orders kept, battles for each)] per round: equal shares of `battles`, ever fewer orders."""
    last = min(LAST_ROUND, orders)
    plan = []
    for number in range(ROUNDS):
        kept = round(orders * (last / orders) ** (number / (ROUNDS - 1)))
        plan.append((kept, max(1, round(battles / ROUNDS / kept))))
    return plan


def planned_battles(orders, battles=CHOOSING, fresh=FRESH):
    """How many battles a whole search of this many orders takes, at most."""
    choosing = sum(kept * each for kept, each in choosing_plan(orders, battles)) if orders > SHOWN else 0
    return choosing + min(orders, SHOWN + 1) * fresh


def affordable(orders, seconds_each, seconds):
    """(battles for choosing, fresh battles per order) so the whole search takes about `seconds`, when one battle
    takes `seconds_each`; never more than the normal numbers, nor fewer than the least ones."""
    share = min(1.0, seconds / max(seconds_each * planned_battles(orders), 1e-9))
    return max(round(CHOOSING * share), LEAST_CHOOSING), max(round(FRESH * share), LEAST_FRESH)


# --- Judging --------------------------------------------------------------------------------
def _clearly_wins_more(a, b):
    """Is a's win chance above b's by more than chance?"""
    return a.per_battle(a.won) - b.per_battle(b.won) > SURE * sqrt(a.win_error() ** 2 + b.win_error() ** 2)


def _clearly_hurts_more(a, b):
    """Do both win equally often, for sure (within SAME_WINS), while a's damage is better by more than chance?"""
    if not a.DAMAGE_COUNTS:
        return False
    doubt = SURE * sqrt(a.win_error() ** 2 + b.win_error() ** 2)
    same = abs(a.per_battle(a.wins) - b.per_battle(b.wins)) + doubt <= SAME_WINS
    return same and a.margin - b.margin > SURE * sqrt(a.margin_error() ** 2 + b.margin_error() ** 2) + HAIR


def placed(tallies):
    """order -> Tally, to Rows, best first. Every order that isn't clearly worse than another one of those left
    gets the same place; within a place the higher win chance comes first, but that is no real difference."""
    left = sorted(tallies, key=lambda order: -tallies[order].score)
    rows = []
    while left:
        leader = tallies[max(left, key=lambda order: tallies[order].won / max(tallies[order].battles, 1))]
        level = [order for order in left if not _clearly_wins_more(leader, tallies[order])]
        level = [order for order in level
                 if not any(_clearly_hurts_more(tallies[other], tallies[order]) for other in level)]
        rows += [Row(order, tallies[order], len(tallies) - len(left) + 1) for order in level]
        left = [order for order in left if order not in level]
    return rows


def _together(tallies):
    """All these results as one (of the same kind of Tally)."""
    first, *others = tallies
    total = replace(first)
    for tally in others:
        total.add(tally)
    return total


def _noise(tallies):
    """How much single battles of one order differ (a variance), from all orders together."""
    free = sum(tally.battles - 1 for tally in tallies)
    if free < len(tallies):   # one battle each shows nothing about that: take all battles as one order's
        together = _together(tallies)
        return max(together.score_spread() / max(together.battles - 1, 1), LEAST_SPREAD)
    return max(sum(tally.score_spread() for tally in tallies) / free, LEAST_SPREAD)


def judge(tallies, kinds):
    """order -> (best guess of its true score, how far off that guess may be, as a variance)."""
    fought = {order: tally for order, tally in tallies.items() if tally.battles}
    if not fought:
        return {}
    noise = _noise(fought.values())
    few = len(fought) < ENOUGH_ROWS * piece_count(len(set(kinds)), len(kinds))
    looks = {order: tuple(kinds[i] for i in order) for order in fought}
    own = noise     # how far orders really are from their forecast (a variance): a start, then measured
    for _ in range(2):
        rows = [(looks[order], tally.score, 1 / (own + noise / tally.battles)) for order, tally in fought.items()]
        if few:      # too few to learn from: expect the average of all, so one unlucky start isn't taken as a fact
            average = sum(score * weight for _, score, weight in rows) / sum(weight for *_, weight in rows)
            expected = dict.fromkeys(fought, average)
        else:
            forecast = fit(rows, len(set(kinds)))
            expected = {order: forecast(looks[order]) for order in fought}
        weights = {order: 1 / (own + noise / t.battles) ** 2 for order, t in fought.items()}
        own = max(sum(weights[o] * ((t.score - expected[o]) ** 2 - noise / t.battles) for o, t in fought.items())
                  / sum(weights.values()), LEAST_SPREAD)
    guesses = {}
    for order, tally in fought.items():
        trust = own / (own + noise / tally.battles)   # in its own battles; the rest goes to the forecast
        guesses[order] = (trust * tally.score + (1 - trust) * expected[order], trust * noise / tally.battles)
    return guesses


def _chance_above(guess, level):
    """The chance that an order with this (guess, variance) truly scores at least `level`."""
    centre, variance = guess
    return 0.5 * (1 + erf((centre - level) / sqrt(2 * max(variance, LEAST_SPREAD))))


# --- The search -----------------------------------------------------------------------------
class _Count:
    """Battles done and planned, for the progress bar."""

    def __init__(self, planned):
        self.done, self.planned = 0, planned


def _fought(fight, asked, tallies, count, rng):
    """Fight `asked` battles ({order: battles}) and add them to `tallies`. Yields after every answer."""
    jobs = []
    for order, battles in asked.items():
        while battles > 0:
            jobs.append((order, min(battles, PIECE), rng.getrandbits(48)))
            battles -= PIECE
    for order, tally in fight(jobs):
        tallies[order].add(tally)
        count.done += tally.battles + tally.errors
        yield


def search(marks, fight, battles=CHOOSING, fresh=FRESH, seed=None, tally=Tally):
    """Yields a View whenever something changed; the last one is `finished`. Simply stop asking to stop.

    marks: one value per minion in the order played (different_orders). fight(jobs): takes a list of (order,
    battles, seed) and yields (order, Tally) as they get done, in any sequence. battles: spent on choosing.
    fresh: battles for each order in the answer. The same seed gives the same answer.
    tally: the kind of Tally that adds up the results, so what "better" means (HalfTally: a tie is half a win)."""
    rng = random.Random(seed)
    marks = list(marks)
    orders = different_orders(marks)
    played = orders[0]
    kinds = [sorted({marks.index(m) for m in marks}).index(marks.index(mark)) for mark in marks]
    plan = choosing_plan(len(orders), battles) if len(orders) > SHOWN else []
    finalists = min(len(orders), SHOWN + 1)   # the ten and the order played, at most
    count = _Count(sum(kept * each for kept, each in plan) + finalists * fresh)
    tallies = {order: tally() for order in orders}
    left, guesses, view = orders, {}, View(0, count.planned, len(orders))
    average = None

    def progress():
        view.done = count.done
        return View(**vars(view))

    yield progress()
    for kept, each in plan:
        left = sorted(left, key=lambda order: -guesses[order][0])[:kept] if guesses else left
        for _ in _fought(fight, dict.fromkeys(left, each), tallies, count, rng):
            yield progress()
        average = average or _together(tallies.values())   # the first round: every order fought equally often
        guesses = judge(tallies, kinds)
        left = [order for order in left if order in guesses]   # one whose every battle hit a program error is out
        if not left:
            break
        best = sorted(left, key=lambda order: -guesses[order][0])[:SHOWN]
        view.rows, view.played = [Row(o, tallies[o]) for o in best], Row(played, tallies[played])
        yield progress()

    shown = [row.order for row in view.rows] or orders
    final = {order: tally() for order in dict.fromkeys([*shown, played])}
    count.planned += (len(final) - finalists) * fresh
    view.planned, view.choosing = count.planned, False
    for step in range(FRESH_STEPS):
        each = fresh * (step + 1) // FRESH_STEPS - fresh * step // FRESH_STEPS
        for _ in _fought(fight, dict.fromkeys(final, each), final, count, rng):
            yield progress()
        _settle(view, final, shown, played, guesses)
        yield progress()
    view.finished = True
    view.average = average or _together(final.values())   # so few orders that all are in the answer
    view.forecast = {order: guess for order, (guess, _) in guesses.items()} or \
        {order: result.score for order, result in final.items()}
    yield progress()


def _settle(view, final, shown, played, guesses):
    """Put the fresh results in the view: places, and what can be said about the orders not shown."""
    view.fresh = True
    view.rows = placed({order: replace(final[order]) for order in shown})
    view.played = next((row for row in view.rows if row.order == played), None) or \
        Row(played, replace(final[played]))
    rest = [guess for order, guess in guesses.items() if order not in final]
    if not view.rows:
        return
    mine = view.played.tally
    top = _together(row.tally for row in view.rows if row.place == 1)   # the first row alone is the luckiest of them
    doubt = top.score_error()
    view.others_as_good = round(sum(_chance_above(guess, top.score - doubt - HAIR) for guess in rest))
    ahead = sum(final[order].score > mine.score for order in shown if order != played)
    view.played_rank = 1 + ahead + round(sum(_chance_above(guess, mine.score) for guess in rest))
    level = [row.order for row in placed(final) if row.place == 1]
    view.played_best = played in level
    view.no_difference = len(level) == len(final) and view.others_as_good >= len(rest) / 2

