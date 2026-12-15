"""Tavern shop odds: made-up pools and rules only (no real card, no private file)."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from math import comb
from pathlib import Path

from autobattle import tavern, tavern_odds
from autobattle.models import DataError
from autobattle.tavern import PoolCard

RULES = {"copies": {"1": 4, "2": 3, "3": 2, "4": 2, "5": 2, "6": 1},
         "shop_size": {"1": 2, "2": 3, "3": 3, "4": 4, "5": 4, "6": 5}, "refresh_cost": 1}
CARDS = [
    PoolCard("A1", "Alpha", 1, ("RED",)),
    PoolCard("A2", "Apex", 1, ("BLUE",)),
    PoolCard("N1", "Nobody", 1, ()),
    PoolCard("B1", "Bravo", 2, ("RED",)),
    PoolCard("D1", "Duet", 2, ("BLUE", "GREEN")),
    PoolCard("G1", "Green", 2, ("GREEN",)),
    PoolCard("ALL1", "Everyone", 2, ("ALL",)),
    PoolCard("C1", "Charlie", 3, ("RED",)),
    PoolCard("X1", "Duos only", 1, ("RED",), duos_only=True),
]
CARDS = [c for c in CARDS if not c.duos_only]   # the loader drops these unless asked


class PoolTests(unittest.TestCase):
    def test_tier_and_lobby_filter(self):
        pool = tavern.build_pool(CARDS, RULES, 2, ["red", "blue"])
        # green-only is out; the dual minion is in because ONE of its types is in the lobby
        self.assertEqual(set(pool.copies), {"A1", "A2", "N1", "B1", "D1", "ALL1"})
        self.assertEqual(pool.copies["A1"], 4)
        self.assertEqual(pool.copies["B1"], 3)
        self.assertEqual(pool.total, 4 * 3 + 3 * 3)

    def test_higher_tier_minions_never_appear(self):
        pool = tavern.build_pool(CARDS, RULES, 1, None)
        self.assertNotIn("B1", pool.copies)
        self.assertNotIn("C1", pool.copies)

    def test_removed_copies_golden_counts_three(self):
        pool = tavern.build_pool(CARDS, RULES, 2, ["RED"], {"A1": 1, "B1_G": 1})
        self.assertEqual(pool.copies["A1"], 3)
        self.assertNotIn("B1", pool.copies)          # 3 copies gone of 3

    def test_missing_copy_count_is_a_clear_error(self):
        with self.assertRaises(DataError):
            tavern.build_pool(CARDS, {"copies": {"1": 4}, "shop_size": {}}, 2, None)
        with self.assertRaisesRegex(DataError, "no copy count"):   # no copies at all: not a KeyError
            tavern.build_pool(CARDS, {}, 2, None)

    def test_rules_file_must_have_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.json"
            for bad in ({"copies": {}}, {"copies": {"1": 4}, "shop_size": {"1": 2}}):
                path.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(DataError):
                    tavern.load_rules(path)
            path.write_text(json.dumps(RULES), encoding="utf-8")
            self.assertEqual(tavern.load_rules(path)["copies"]["2"], 3)
            with self.assertRaises(DataError):
                tavern.load_rules(Path(d) / "missing.json")

    def test_pool_cards_from_card_file(self):
        raw = [{"id": "Z1", "name": "Zed", "type": "MINION", "techLevel": 2, "races": ["RED"],
                "isBattlegroundsPoolMinion": True},
               {"id": "Z2", "name": "Zoo", "type": "MINION", "techLevel": 2, "race": "BLUE",
                "isBattlegroundsPoolMinion": True, "isBattlegroundsDuosExclusive": True},
               {"id": "Z3", "name": "Not pool", "type": "MINION", "techLevel": 2}]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "cards.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertEqual([c.card_id for c in tavern.load_pool_cards(path)], ["Z1"])
            both = tavern.load_pool_cards(path, duos=True)
            self.assertEqual([c.card_id for c in both], ["Z1", "Z2"])
            self.assertEqual(both[1].races, ("BLUE",))


class ExactMathTests(unittest.TestCase):
    def test_one_refresh_matches_hand_count(self):
        # 10 copies, 2 of them the target, shop of 3: 1 - C(8,3)/C(10,3)
        self.assertAlmostEqual(tavern.p_at_least_one(10, 2, 3), 1 - comb(8, 3) / comb(10, 3))
        self.assertAlmostEqual(tavern.p_at_least_one(10, 2, 3), 1 - 56 / 120)

    def test_edges(self):
        self.assertEqual(tavern.p_at_least_one(10, 0, 3), 0.0)
        self.assertEqual(tavern.p_at_least_one(10, 10, 3), 1.0)
        self.assertEqual(tavern.p_at_least_one(2, 1, 5), 1.0)   # shop shows everything left
        self.assertEqual(tavern.odds_in_rolls(10, 2, 3, rolls=0), 0.0)

    def test_expected_copies_is_slots_times_share(self):
        self.assertAlmostEqual(tavern.expected_copies(20, 5, 4), 1.0)

    def test_rolls_without_hidden_are_independent(self):
        p = tavern.p_at_least_one(30, 3, 4)
        self.assertAlmostEqual(tavern.odds_in_rolls(30, 3, 4, 5), 1 - (1 - p) ** 5)

    def test_hidden_does_not_change_one_refresh(self):
        # uniformly random hidden copies: one shop is still a uniform draw from all copies
        one = tavern.odds_in_rolls(30, 3, 4, 1)
        for hidden in (1, 7, 20):
            self.assertAlmostEqual(tavern.odds_in_rolls(30, 3, 4, 1, hidden), one)

    def test_hidden_changes_many_refreshes(self):
        # the same hidden set stays out, so refreshes are correlated: the chance of
        # seeing the card at least once in many refreshes is LOWER than with nothing hidden
        free = tavern.odds_in_rolls(30, 3, 4, 6, 0)
        hid = tavern.odds_in_rolls(30, 3, 4, 6, 15)
        self.assertLess(hid, free)

    def test_everything_hidden_or_nothing_left(self):
        self.assertEqual(tavern.odds_in_rolls(10, 2, 3, 3, hidden=10), 0.0)

    def test_table_sorted_and_ids(self):
        pool = tavern.build_pool(CARDS, RULES, 2, ["RED", "BLUE"], {"A1": 3})
        rows = tavern_odds.odds_table(pool, 3, rolls=2)
        self.assertEqual([r.card_id for r in rows][-1], "A1")   # fewest copies, last
        self.assertGreater(sum(r.one for r in rows), 0)
        self.assertEqual(tavern.find_cards(pool, "apex"), ["A2"])
        self.assertEqual(sorted(tavern.ids_of_type(pool, "blue")), ["A2", "ALL1", "D1"])
        self.assertEqual(tavern.ids_of_tier(pool, 2), ["B1", "D1", "ALL1"])


GOLD_RULES = dict(RULES, gold={"start": 3, "per_turn": 1, "max": 5},
                  assumed_tier_by_turn=[1, 2, 3])


class OddsTableTests(unittest.TestCase):
    """The table of every minion and one minion across refreshes, tiers and turns."""

    def setUp(self):
        self.pool = tavern.build_pool(CARDS, RULES, 2, ["RED", "BLUE"])
        self.total = self.pool.total

    def test_one_row_per_minion_matching_the_exact_formula(self):
        rows = tavern_odds.odds_table(self.pool, 3, hidden=5, rolls=4)
        self.assertEqual({r.card_id for r in rows}, set(self.pool.copies))
        for r in rows:
            self.assertAlmostEqual(r.one, tavern.odds_in_rolls(self.total, r.copies, 3, 1, 5))
            self.assertAlmostEqual(r.within, tavern.odds_in_rolls(self.total, r.copies, 3, 4, 5))
        self.assertEqual(rows[0].one, max(r.one for r in rows))

    def test_expected_refreshes_is_one_over_p_without_hidden(self):
        p = tavern.odds_in_rolls(30, 3, 4, 1)
        self.assertAlmostEqual(tavern.expected_rolls_to_see(30, 3, 4), 1 / p)
        self.assertEqual(tavern.expected_rolls_to_see(10, 2, 3, hidden=10), float("inf"))

    def test_expected_refreshes_matches_simulation(self):
        import random
        rng, runs, total = random.Random(3), 20000, 0
        flat = ["t"] * 5 + ["x"] * 25
        for _ in range(runs):          # 3 hidden copies out once (cannot take all 5), refresh until seen
            live = rng.sample(flat, len(flat) - 3)
            n = 1
            while "t" not in rng.sample(live, 4):
                n += 1
            total += n
        self.assertAlmostEqual(total / runs, tavern.expected_rolls_to_see(30, 5, 4, hidden=3), delta=0.15)

    def test_by_roll_is_cumulative_exact_and_matches_simulation(self):
        curve = tavern.odds_by_roll(30, 3, 4, 6, hidden=9)
        for k, value in enumerate(curve, 1):
            self.assertAlmostEqual(value, tavern.odds_in_rolls(30, 3, 4, k, 9))
        self.assertEqual(sorted(curve), curve)
        pool = tavern.build_pool([PoolCard("T", "T", 1, ())], {"copies": {"1": 3}, "shop_size": {"1": 4}}, 1)
        pool.copies["F"] = 27
        pool.cards["F"] = PoolCard("F", "F", 1, ())
        for k in (1, 3, 6):
            sim = tavern.simulate(pool, 4, ["T"], k, 9, runs=20000, seed=2)
            self.assertAlmostEqual(sim.at_least_one, curve[k - 1], delta=0.015)

    def test_filter_and_sort(self):
        rows = tavern_odds.odds_table(self.pool, 3)
        self.assertEqual({r.card_id for r in tavern_odds.filter_rows(rows, "blue t2")},
                         {r.card_id for r in rows if r.tier == 2 and "BLUE" in r.races})
        self.assertEqual(tavern_odds.filter_rows(rows, "zzz"), [])
        by_tier = tavern_odds.sort_rows(rows, "tier", descending=True)
        self.assertEqual([r.tier for r in by_tier], sorted((r.tier for r in rows), reverse=True))
        by_name = tavern_odds.sort_rows(rows, "name")
        self.assertEqual([r.name for r in by_name], sorted(r.name for r in rows))
        self.assertEqual(set(tavern_odds.ROW_FIELDS), {"name", "tier", "types", "copies", "one", "within", "expected"})

    def test_by_tier_zero_below_own_tier_and_matches_pool(self):
        out = tavern_odds.odds_by_tier(CARDS, RULES, "C1", ["RED"], rolls=3)
        self.assertEqual([t.can_appear for t in out], [False, False, True, True, True, True])
        pool = tavern.build_pool(CARDS, RULES, 4, ["RED"])
        self.assertAlmostEqual(out[3].one, tavern.odds_in_rolls(pool.total, 2, 4, 1))
        self.assertAlmostEqual(out[3].within, tavern.odds_in_rolls(pool.total, 2, 4, 3))
        self.assertEqual(out[3].slots, 4)

    def test_gold_curve_and_lists(self):
        self.assertEqual([tavern_odds.gold_for_turn(GOLD_RULES, t) for t in (1, 2, 3, 4, 9)], [3, 4, 5, 5, 5])
        self.assertEqual(tavern_odds.parse_numbers("1, 2;3"), [1, 2, 3])
        self.assertEqual(tavern_odds.parse_numbers(""), [])
        with self.assertRaises(DataError):
            tavern_odds.parse_numbers("1,x")
        with self.assertRaises(DataError):
            tavern_odds.gold_for_turn(RULES, 1)

    def test_by_turn_uses_free_shop_plus_refreshes_and_accumulates(self):
        out = tavern_odds.odds_by_turn(CARDS, GOLD_RULES, "B1", ["RED"], 4)
        self.assertEqual([t.tier for t in out], [1, 2, 3, 3])          # last tier repeats
        self.assertEqual([t.refreshes for t in out], [4, 5, 6, 6])     # all gold + the free shop
        self.assertEqual([t.can_appear for t in out], [False, True, True, True])
        self.assertEqual(out[0].this_turn, 0.0)
        pool2 = tavern.build_pool(CARDS, GOLD_RULES, 2, ["RED"])
        self.assertAlmostEqual(out[1].this_turn, tavern.odds_in_rolls(pool2.total, 3, 3, 5))
        self.assertAlmostEqual(out[1].by_end, out[1].this_turn)
        miss = (1 - out[1].this_turn) * (1 - out[2].this_turn)
        self.assertAlmostEqual(out[2].by_end, 1 - miss)

    def test_by_turn_settable_assumptions(self):
        out = tavern_odds.odds_by_turn(CARDS, GOLD_RULES, "B1", ["RED"], 3, tiers=[2], refresh_gold=[1, 0])
        self.assertEqual([t.tier for t in out], [2, 2, 2])
        self.assertEqual([t.refresh_gold for t in out], [1, 0, 0])
        self.assertEqual([t.refreshes for t in out], [2, 1, 1])
        capped = tavern_odds.odds_by_turn(CARDS, GOLD_RULES, "B1", ["RED"], 1, tiers=[2], refresh_gold=[99])
        self.assertEqual(capped[0].refresh_gold, 3)                    # cannot spend more than the gold
        with self.assertRaises(DataError):
            tavern_odds.odds_by_turn(CARDS, RULES, "B1", ["RED"], 2, tiers=[2])   # no gold curve


class MonteCarloTests(unittest.TestCase):
    def setUp(self):
        self.pool = tavern.build_pool(CARDS, RULES, 2, ["RED", "BLUE"])
        self.total = self.pool.total

    def test_seeded_is_repeatable(self):
        a = tavern.simulate(self.pool, 3, ["A1"], 3, 4, runs=500, seed=5)
        b = tavern.simulate(self.pool, 3, ["A1"], 3, 4, runs=500, seed=5)
        self.assertEqual((a.first, a.at_least_one), (b.first, b.at_least_one))

    def check(self, target, rolls, hidden):
        c = self.pool.copies_of(target)
        sim = tavern.simulate(self.pool, 3, target, rolls, hidden, runs=20000, seed=11)
        self.assertAlmostEqual(sim.first, tavern.odds_in_rolls(self.total, c, 3, 1, hidden), delta=0.02)
        self.assertAlmostEqual(sim.at_least_one, tavern.odds_in_rolls(self.total, c, 3, rolls, hidden), delta=0.02)
        self.assertAlmostEqual(sim.mean_copies, tavern.expected_copies(self.total, c, 3), delta=0.02)

    def test_card_no_hidden(self):
        self.check(["A1"], 4, 0)

    def test_card_with_hidden(self):
        self.check(["B1"], 4, 12)

    def test_a_whole_type(self):
        self.check(tavern.ids_of_type(self.pool, "RED"), 3, 6)


class CommandLineTests(unittest.TestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, redirect_stdout(out), redirect_stderr(io.StringIO()):
            rules, cards = Path(d) / "rules.json", Path(d) / "cards.json"
            rules.write_text(json.dumps(GOLD_RULES), encoding="utf-8")
            cards.write_text(json.dumps([
                {"id": c.card_id, "name": c.name, "type": "MINION", "techLevel": c.tier,
                 "races": list(c.races), "isBattlegroundsPoolMinion": True} for c in CARDS]), encoding="utf-8")
            code = tavern.main(["--rules", str(rules), "--cards", str(cards), *argv])
        return code, out.getvalue()

    def test_card_and_type(self):
        code, text = self.run_cli("--tier", "2", "--types", "RED,BLUE", "--card", "Bravo",
                                  "--type", "red", "--gold", "3", "--mc", "200", "--seed", "1", "--top", "2")
        self.assertEqual(code, 0)
        self.assertIn("3 refresh(es)", text)
        self.assertIn("card Bravo: 3 copies left of 21", text)
        self.assertIn("any RED minion", text)
        self.assertIn("Monte Carlo 200 runs, seed 1", text)
        self.assertIn("not odds seen in real games", text)

    def test_all_by_tier_and_by_turn(self):
        code, text = self.run_cli("--tier", "2", "--types", "RED,BLUE", "--all", "--rolls", "3")
        self.assertEqual(code, 0)
        self.assertIn("Every minion that can appear", text)
        self.assertIn("Bravo (T2, RED) x3:", text)
        code, text = self.run_cli("--card", "Bravo", "--types", "RED", "--by-tier", "--rolls", "2")
        self.assertEqual(code, 0)
        self.assertIn("tier 1: cannot appear", text)
        self.assertIn("tier 2: 3 of", text)
        code, text = self.run_cli("--card", "Bravo", "--types", "RED", "--by-turn", "--turns", "3",
                                  "--tiers", "2", "--refresh-gold", "1")
        self.assertEqual(code, 0)
        self.assertIn("ASSUMED: gold 3 on turn 1", text)
        self.assertIn("turn 3: tier 2, gold 5, 2 shops", text)
        self.assertEqual(self.run_cli("--card", "Nobody-here", "--by-turn")[0], 1)
        self.assertEqual(self.run_cli("--all")[0], 1)                  # --tier missing

    def test_unknown_card_reports_error(self):
        code, _ = self.run_cli("--tier", "1", "--card", "Charlie")
        self.assertEqual(code, 1)


class ShopCheckTests(unittest.TestCase):
    """tools/shop_check on a made-up log (the one test_game_story uses)."""

    def read(self):
        from tests.test_game_story import story_log
        from tools.shop_check import ShopReader
        reader = ShopReader()
        for line in story_log():
            reader.feed(line + "\n")
        return reader

    def test_each_new_shop_is_noted_with_its_game_and_turn(self):
        reader = self.read()
        self.assertEqual([len(shop) for _d, _t, shop, _h, _g, _n in reader.shops], [2, 2, 1, 1])
        self.assertEqual([(g, n) for _d, _t, _s, _h, g, n in reader.shops], [(1, 1)] * 3 + [(1, 2)])
        self.assertFalse(any(duos for duos, *_ in reader.shops))

    def test_report_counts_sizes_and_types_and_never_odds(self):
        from types import SimpleNamespace
        from tools.shop_check import report
        reader = self.read()
        tier = 2
        shops = [(d, tier, shop, held, g, n) for d, _t, shop, held, g, n in reader.shops]
        info = {c: SimpleNamespace(tier=1, races=["RED"]) for _d, _t, shop, _h, _g, _n in shops for c in shop}
        reader.shops = shops
        import tools.shop_check as tool
        original, tool.read_file = tool.read_file, lambda path: reader
        try:
            result = report([Path("made-up.log")], info, RULES)
        finally:
            tool.read_file = original
        self.assertEqual(dict(result["sizes"][(False, 2)]), {2: 2, 1: 2})
        self.assertEqual(dict(result["shown_tiers"][2]), {1: 6})
        self.assertEqual(result["over"], [])
        self.assertEqual(result["games"][0][4], ["RED"])


if __name__ == "__main__":
    unittest.main()
