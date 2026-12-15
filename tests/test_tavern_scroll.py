"""The endless tavern list: made-up pools and rules, seeded, no window."""

import unittest
from collections import Counter

from autobattle import tavern, tavern_scroll as ts
from autobattle.tavern import PoolCard

RULES = {"copies": {"1": 4, "2": 3, "3": 2, "4": 2, "5": 2, "6": 1},
         "shop_size": {"1": 2, "2": 3, "3": 3, "4": 4, "5": 4, "6": 5}, "refresh_cost": 1}
CARDS = [PoolCard("A1", "Alpha", 1, ("RED",), attack=2, health=3), PoolCard("A2", "Apex", 1, ("BLUE",)),
         PoolCard("N1", "Nobody", 1, ()), PoolCard("B1", "Bravo", 2, ("RED",)),
         PoolCard("G1", "Green", 2, ("GREEN",)), PoolCard("Y1", "Yellow", 2, ("YELLOW",)),
         PoolCard("ALL1", "Everyone", 2, ("ALL",)), PoolCard("C1", "Charlie", 3, ("RED",)),
         PoolCard("P1", "Purple", 3, ("PURPLE",))]


def feed(**kw):
    return ts.Feed(CARDS, RULES, ts.Settings(**{"tier": 2, "lobby": ("RED", "BLUE", "GREEN", "YELLOW", "PURPLE"),
                                                 "seed": 7, **kw}))


class LobbyTests(unittest.TestCase):
    def test_chosen_types_kept_random_ones_filled_and_repeatable(self):
        types = ts.lobby_types_in(CARDS)
        self.assertEqual(types, ["BLUE", "GREEN", "PURPLE", "RED", "YELLOW"])
        got = ts.resolve_lobby(("red", "random", "RED", "nonsense", "random"), types, 3)
        self.assertEqual(got[0], "RED")
        self.assertEqual(len(set(got)), 5)
        self.assertEqual(got, ts.resolve_lobby(("red", "random", "RED", "nonsense", "random"), types, 3))

    def test_fewer_types_than_five_gives_what_exists(self):
        self.assertEqual(sorted(ts.resolve_lobby((ts.RANDOM,) * 5, ["A", "B"], 1)), ["A", "B"])


class RowTests(unittest.TestCase):
    def test_same_seed_same_rows_and_other_seed_differs(self):
        a, b, c = feed(), feed(), feed(seed=8)
        for f in (a, b, c):
            f.ensure(30)
        self.assertEqual([a.row(i) for i in range(1, 31)], [b.row(i) for i in range(1, 31)])
        self.assertNotEqual([a.row(i) for i in range(1, 31)], [c.row(i) for i in range(1, 31)])

    def test_rows_never_exceed_pool_copies_and_have_shop_size(self):
        f = feed()
        f.ensure(200)
        for i in range(1, 201):
            shop = f.row(i)
            self.assertEqual(len(shop), 3)
            for card, n in Counter(shop).items():
                self.assertLessEqual(n, f.pool.copies[card])

    def test_hidden_copies_are_out_for_the_whole_run(self):
        f = feed(hidden=len(feed().live) - 1)     # one copy left in the pool
        f.ensure(20)
        self.assertEqual(len({c for i in range(1, 21) for c in f.row(i)}), 1)

    def test_old_rows_are_dropped_but_still_tallied(self):
        f = feed()
        f.ensure(ts.CHUNK * (ts.MAX_CHUNKS + 3))
        self.assertIsNone(f.row(1))
        self.assertEqual(f.first_kept, ts.CHUNK * 3 + 1)
        self.assertIsNotNone(f.row(f.count))
        self.assertEqual(len(f._chunks), ts.MAX_CHUNKS)
        self.assertEqual(sum(f.card_copies.values()), f.count * 3)

    def test_row_out_of_range_is_none(self):
        f = feed()
        f.ensure(5)
        self.assertIsNone(f.row(0))
        self.assertIsNone(f.row(6))


class TallyTests(unittest.TestCase):
    def test_simulated_rate_is_near_the_exact_rate(self):
        f = feed(seed=1)
        f.ensure(20000)
        card, kind = f.tally(["A1"], ["RED"])
        self.assertAlmostEqual(card.rate, card.exact_rate, delta=0.02)
        self.assertAlmostEqual(kind.rate, kind.exact_rate, delta=0.02)
        self.assertAlmostEqual(card.copies_per_row, card.exact_copies, delta=0.02)
        total = f.pool.total
        left = f.pool.copies["A1"]
        self.assertAlmostEqual(card.exact_rate, tavern.p_at_least_one(total, left, 3))

    def test_all_types_minion_counts_for_every_type_and_unknowns_are_skipped(self):
        f = feed()
        self.assertEqual(f.types_of("ALL1"), frozenset(f.lobby))
        self.assertEqual(f.tally(["ZZ"], ["NOPE"]), [])


class ViewMathTests(unittest.TestCase):
    def test_rows_in_view(self):
        self.assertEqual(ts.rows_in_view(0, 300, 100, 50, margin=0), (1, 4))
        self.assertEqual(ts.rows_in_view(1000, 300, 100, 50), (10, 15))
        self.assertEqual(ts.rows_in_view(0, 300, 100, 0), (1, 0))
        first, last = ts.rows_in_view(9000, 300, 100, 20)   # scrolled past the end: nothing to draw
        self.assertGreater(first, last)

    def test_needs_more_near_the_end(self):
        self.assertTrue(ts.needs_more(4000, 500, 100, 50))
        self.assertFalse(ts.needs_more(0, 500, 100, 50))


if __name__ == "__main__":
    unittest.main()
