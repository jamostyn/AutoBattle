"""The best-order search on made-up fights whose true answer is known (no battles, no window): which orders
there are, how well the list finds the best, what it claims about orders that are equal, and its words."""

import random
import unittest
from itertools import permutations

from autobattle import order_model, order_text
from autobattle.order_search import (HalfTally, Row, Tally, View, affordable, choosing_plan, different_orders, placed,
                                     planned_battles, search, FRESH, CHOOSING)


def made_up_fight(chance, damage=lambda order: 5, asked=None):
    """A `fight` whose order wins with chance(order), dealing damage(order); it loses 5 otherwise."""
    def fight(jobs):
        for order, battles, seed in jobs:
            if asked is not None:
                asked.append((order, battles, seed))
            rng = random.Random(seed)
            wins = sum(rng.random() < chance(order) for _ in range(battles))
            deal = damage(order)
            yield order, Tally(wins=wins, losses=battles - wins, dealt=deal * wins, taken=5 * (battles - wins),
                               squares=deal * deal * wins + 25 * (battles - wins))
    return fight


def last(views):
    for view in views:
        pass
    return view


def tally(wins, battles, dealt=5):
    return Tally(wins=wins, losses=battles - wins, dealt=dealt * wins, taken=0, squares=dealt * dealt * wins)


class OrderTests(unittest.TestCase):
    def test_every_different_order_once_and_the_one_played_first(self):
        """Catches: identical copies counted twice, an order left out, the played order lost."""
        self.assertEqual(len(different_orders("abcdefg")), 5040)
        orders = different_orders(["a", "b", "a", "a"])
        self.assertEqual(len(orders), 4)
        self.assertEqual(orders[0], (0, 1, 2, 3))
        self.assertEqual(len({tuple("abaa"[i] for i in order) for order in orders}), 4)
        self.assertEqual(different_orders([["list"], ["list"]]), [(0, 1)])   # marks need not be hashable


class SearchTests(unittest.TestCase):
    def test_small_board_lists_the_true_best_in_first_place(self):
        """24 orders with known chances. Catches: the best dropped or put behind a worse one, results of an
        order booked on another, the played order without its own numbers."""
        rng = random.Random(4)
        chance = {order: rng.uniform(0.2, 0.7) for order in permutations(range(4))}
        best = max(chance, key=chance.get)
        chance[best] = 0.8
        view = last(search("abcd", made_up_fight(chance.get), battles=6000, fresh=600, seed=1))
        self.assertTrue(view.finished and view.fresh)
        self.assertEqual(view.rows[0].order, best)
        self.assertEqual([row.place for row in view.rows][:2], [1, 2])
        self.assertEqual(len(view.rows), 10)
        self.assertEqual(view.played.order, (0, 1, 2, 3))
        for row in [*view.rows, view.played]:
            self.assertEqual(row.tally.battles, 600)
            self.assertAlmostEqual(row.tally.wins / 600, chance[row.order], delta=0.1)
        self.assertAlmostEqual(view.average.score, sum(chance.values()) / 24, delta=0.04)   # not of the good ones only
        self.assertEqual(set(view.forecast), set(chance))
        ranked = sorted(chance, key=view.forecast.get)
        self.assertLess(sum(chance[order] for order in ranked[:8]), sum(chance[order] for order in ranked[-8:]) - 1)
        true_rank = 1 + sum(c > chance[0, 1, 2, 3] for c in chance.values())
        self.assertAlmostEqual(view.played_rank, true_rank, delta=3)

    def test_the_forecast_finds_the_best_where_luck_alone_would_not(self):
        """720 orders, 3 battles each in the first round: the win chance follows the minions' places. Catches:
        the forecast not used, or built on the wrong places."""
        def chance(order):
            return 0.2 + 0.1 * (6 - order.index(5)) + (0.1 if order.index(1) == order.index(0) + 1 else 0)
        view = last(search("abcdef", made_up_fight(chance), battles=10000, fresh=300, seed=2))
        self.assertGreaterEqual(sum(chance(row.order) > 0.89 for row in view.rows), 9)   # 24 of 720 are that good

    def test_equal_orders_are_called_equal(self):
        """Catches: a ranking claimed among orders that only differ by luck (the point of the fresh battles)."""
        claimed, as_good = 0, []
        for seed in range(60):
            view = last(search("abcd", made_up_fight(lambda order: 0.5), battles=2000, fresh=400, seed=seed))
            claimed += any(row.place != 1 for row in view.rows)
            as_good.append(view.others_as_good)
        self.assertLessEqual(claimed, 8)                     # about 3 expected (order_search.SURE)
        self.assertGreater(sum(as_good) / len(as_good), 5)   # about half of the 14 not listed: an equal order
                                                             # counts half, as it is as likely below as above

    def test_shown_numbers_are_not_flattered_by_the_choosing(self):
        """All orders win 50%. Catches: the battles that picked the ten counted in the numbers shown."""
        shares = []
        for seed in range(30):
            view = last(search("abcde", made_up_fight(lambda order: 0.5), battles=1500, fresh=60, seed=seed))
            shares += [row.tally.wins / row.tally.battles for row in view.rows]
        self.assertAlmostEqual(sum(shares) / len(shares), 0.5, delta=0.015)   # with them it is above 0.6

    def test_damage_decides_only_between_orders_that_win_equally_often(self):
        """Catches: damage ignored when every order wins (or loses) all its battles, or damage beating a
        difference in win chance that may well be real."""
        view = last(search("abc", made_up_fight(lambda order: 1.0, lambda order: 9 if order[0] == 2 else 4), fresh=500, seed=1))
        self.assertEqual([row.place for row in view.rows], [1, 1, 3, 3, 3, 3])
        self.assertTrue(all(row.order[0] == 2 for row in view.rows[:2]))
        self.assertFalse(view.no_difference)
        rows = placed({"a": tally(600, 1000, dealt=3), "b": tally(580, 1000, dealt=9)})
        self.assertEqual([(row.order, row.place) for row in rows], [("a", 1), ("b", 1)])   # can't be told apart
        rows = placed({"a": tally(700, 1000, dealt=3), "b": tally(580, 1000, dealt=9)})
        self.assertEqual([(row.order, row.place) for row in rows], [("a", 1), ("b", 2)])

    def test_a_tie_can_count_as_half_a_win(self):
        """Orders starting with minion 0 win 50% and never tie, the others win 40% and tie 40%. Catches: ties left out
        of the choosing or of the places, a sure 50% taken for less sure, damage deciding where only the score counts."""
        def fight(jobs):
            for order, battles, seed in jobs:
                rng, result = random.Random(seed), Tally()
                for _ in range(battles):
                    luck, first = rng.random(), order[0] == 0
                    won = luck < (0.5 if first else 0.4)
                    tied = not won and not first and luck < 0.8
                    result.add(Tally(won, tied, not won and not tied, dealt=20 * won * first, squares=400 * won * first))
                yield order, result
        half, plain = (last(search("abcd", fight, battles=4000, fresh=600, seed=3, tally=kind)) for kind in (HalfTally, Tally))
        self.assertFalse(any(row.order[0] == 0 for row in half.rows))
        self.assertEqual(plain.rows[0].order[0], 0)
        self.assertAlmostEqual(half.average.score, 0.575, delta=0.03)
        sure, unsure = HalfTally(ties=100), HalfTally(wins=50, losses=50)
        self.assertEqual((sure.score, unsure.score), (0.5, 0.5))
        self.assertLess(sure.win_error(), unsure.win_error() / 5)
        rows = placed({"a": HalfTally(ties=1000), "b": HalfTally(ties=1000, dealt=0, taken=9000, squares=81000)})
        self.assertEqual([row.place for row in rows], [1, 1])

    def test_order_that_does_not_matter(self):
        """Catches: a false "best" when the result is always the same."""
        view = last(search("abcd", made_up_fight(lambda order: 1.0), battles=2000, fresh=100, seed=1))
        self.assertTrue(view.no_difference and view.played_best)
        self.assertIn("no measurable difference", order_text.verdict(view))

    def test_one_order_only(self):
        view = last(search("aaa", made_up_fight(lambda order: 0.5), fresh=100, seed=1))
        self.assertEqual((view.orders, len(view.rows), view.done), (1, 1, 100))
        self.assertIn("only one order", order_text.verdict(view))

    def test_same_seed_same_answer_whatever_the_sequence_of_replies(self):
        """Catches: an answer that depends on which helper program was quicker."""
        fight = made_up_fight(lambda order: 0.3 + 0.1 * order[0])

        def backwards(jobs):
            return reversed(list(fight(jobs)))
        one, two = (last(search("abcd", f, battles=2000, fresh=90, seed=7)) for f in (fight, backwards))
        self.assertEqual(vars(one), vars(two))

    def test_early_lists_progress_and_fresh_seeds(self):
        """Catches: nothing to see until the end, progress past 100%, a battle fought again in the fresh round."""
        asked = []
        views = list(search("abcd", made_up_fight(lambda order: 0.5, asked=asked), battles=2000, fresh=300, seed=1))
        first = next(i for i, view in enumerate(views) if view.rows)
        self.assertLess(views[first].done, views[-1].planned / 3)
        self.assertFalse(views[first].fresh)
        self.assertEqual([v.done for v in views], sorted(v.done for v in views))
        self.assertEqual(views[-1].done, views[-1].planned)
        self.assertEqual(len({seed for _, _, seed in asked}), len(asked))

    def test_an_order_that_only_gives_program_errors_is_left_out(self):
        """Catches: errors counted as losses or ties, or a division by zero."""
        fight = made_up_fight(lambda order: 0.5)

        def broken(jobs):
            for order, result in fight(jobs):
                yield order, Tally(errors=result.battles) if order[0] == 3 else result
        view = last(search("abcd", broken, battles=2000, fresh=100, seed=1))
        self.assertTrue(view.finished)
        self.assertFalse(any(row.order[0] == 3 for row in view.rows))
        last(search("abcd", lambda jobs: ((o, Tally(errors=n)) for o, n, _ in jobs), battles=2000, fresh=100, seed=1))

    def test_plan(self):
        """Catches: an order never fought, a slow fight given the full number of battles."""
        plan = choosing_plan(5040)
        self.assertEqual(plan[0][0], 5040)
        self.assertEqual([kept for kept, _ in plan], sorted((kept for kept, _ in plan), reverse=True))
        self.assertEqual(affordable(5040, 0.0001, 90), (CHOOSING, FRESH))
        battles, fresh = affordable(5040, 0.002, 90)
        self.assertAlmostEqual(planned_battles(5040, battles, fresh) * 0.002, 90, delta=10)


class ModelTests(unittest.TestCase):
    def test_finds_the_pieces_and_survives_too_few_orders(self):
        """Catches: places and neighbours mixed up; a crash when there are fewer orders than numbers to find."""
        def value(order):
            return 3 * order.index(2) - order.index(0) + \
                (4 if any(pair == (1, 3) for pair in zip(order, order[1:])) else 0)
        orders = list(permutations(range(4)))
        forecast = order_model.fit([(order, value(order), 1.0) for order in orders[:-4]], 4)
        for order in orders[-4:]:    # never shown to it
            self.assertAlmostEqual(forecast(order), value(order), delta=0.5)
        order_model.fit([(orders[0], 1.0, 1.0)], 4)(orders[5])


class TextTests(unittest.TestCase):
    def test_which_minions_to_move(self):
        """Catches: every minion marked when one was moved."""
        self.assertEqual(order_text.moved((0, 1, 2, 3)), [])
        self.assertEqual(order_text.moved((3, 0, 1, 2)), [0])
        self.assertEqual(order_text.moved((1, 2, 3, 0)), [3])
        self.assertEqual(order_text.cell_note((3, 0, 1, 2), 0), "from 4th")
        self.assertEqual(order_text.cell_note((3, 0, 1, 2), 1), "1st")
        self.assertEqual([order_text.ordinal(n) for n in (1, 2, 3, 11, 22, 113, 1201)],
                         ["1st", "2nd", "3rd", "11th", "22nd", "113th", "1,201st"])

    def test_numbers_places_and_rank(self):
        """Catches: a difference from the played order with the wrong sign, shared places shown as a ranking."""
        a, b = Row("ab", tally(700, 1000), 1), Row("ba", tally(690, 1000), 1)
        c = Row("xx", tally(400, 1000), 3)
        self.assertEqual([order_text.place_text([a, b, c], row) for row in (a, b, c)], ["1-2", "1-2", "3"])
        win, tie, loss, damage, against = order_text.number_texts(a, c)
        self.assertEqual((win, tie), ("70.00%\n±2.84", "0%\n±0.20"))
        self.assertEqual(damage, "3.50 dealt\n0 taken")
        self.assertEqual(against, "win +30.00\ndmg +1.50")
        view = View(10, 10, 5040, [a, b], c, finished=True, fresh=True, played_rank=1201, others_as_good=12)
        self.assertEqual(order_text.played_text(view), "about 1,201st of 5,040")
        self.assertIn("first 2 can't be told apart", order_text.verdict(view))
        self.assertIn("12 orders not listed", order_text.verdict(view))

    def test_early_and_stopped_lists_say_so(self):
        """Catches: flattering first numbers shown without a word."""
        view = View(5, 10, 24, [Row("ab", tally(7, 10))], Row("ab", tally(7, 10)))
        self.assertIn("First look", order_text.verdict(view))
        self.assertIn("too good", order_text.verdict(view, stopped=True))

    def test_cards_the_simulator_does_not_know_are_named(self):
        """Catches: a fight with an effect the app skips answered without a warning."""
        lines = order_text.notes(View(0, 0, 0), ["Rustle (missing)"], duos=True)
        self.assertIn("Rustle (missing)", lines[0])
        self.assertIn("Hindsight", lines[-1])


if __name__ == "__main__":
    unittest.main()
