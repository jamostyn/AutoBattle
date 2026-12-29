"""The best-order search's battles: the rearranged boards, and the helper programs that fight them (real copies
of this program, started without a window)."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from autobattle import best_order, compat, entry, order_crew
from autobattle.card_file import load_cards
from autobattle.custom import Script
from autobattle.models import DataError, Slot, Warband
from autobattle.order_crew import Crew, best_orders, helper_count
from autobattle.order_fights import EachBoard, PanelSetup, fight_order, marks, panel, rearranged
from autobattle.order_search import Tally, View
from autobattle.replay_fight import DuosSetup, FightSetup, simulate
from tests.helpers import PROJECT_ROOT, mk
from tests.test_battle_replay import TEXT_CARDS, fake_file


def solo(**options):
    minions = {m.name: m for m in (mk("Big", 4, 6), mk("Mid", 3, 3), mk("Small", 1, 2), mk("Foe", 3, 5))}
    you = Warband("you", 2, [Slot("Big"), Slot("Mid", keywords=["taunt"]), Slot("Small", attack=2)])
    return FightSetup(minions, you, Warband("them", 2, [Slot("Foe"), Slot("Foe")]), **options)


JOBS = [(order, 30, seed) for seed, order in enumerate([(0, 1, 2), (2, 1, 0), (1, 0, 2), (2, 0, 1)] * 4)]


def two_boards(kind, **options):
    """solo() against a board it always beats and one it always loses to."""
    fights = [solo(**options), solo(**options)]
    fights[0].warband_b = Warband("weak", 1, [Slot("Small", attack=0, health=1)])
    fights[1].warband_b = Warband("strong", 1, [Slot("Foe", attack=90, health=90)] * 7)
    return panel(fights, kind)


def here(setup, jobs=JOBS):
    """What each order's jobs give when fought in this program."""
    return added((order, fight_order(setup, order, battles, seed)) for order, battles, seed in jobs)


def added(answers):
    total = {}
    for order, tally in answers:
        total.setdefault(order, Tally()).add(tally)
    return total


class FightTests(unittest.TestCase):
    def test_only_your_minions_move_and_everything_on_them_moves_along(self):
        """Catches: stats left behind at the old place, the opponent rearranged, the fight itself changed."""
        setup = solo(damage_cap=5)
        before = copy.deepcopy(setup)
        moved = rearranged(setup, (2, 0, 1))
        self.assertEqual([(s.minion, s.attack, s.keywords) for s in moved.warband_a.slots],
                         [("Small", 2, None), ("Big", None, None), ("Mid", None, ["taunt"])])
        self.assertEqual((moved.warband_b, moved.damage_cap), (before.warband_b, 5))
        self.assertEqual(setup, before)
        several = panel([setup, replace(setup, warband_b=Warband("others", 1, [Slot("Big")]))])
        for one, foe in zip(rearranged(several, (2, 0, 1)).fights, ("Foe", "Big")):
            self.assertEqual((one.warband_a, one.warband_b.slots[0].minion), (moved.warband_a, foe))
        self.assertEqual(marks(several), marks(setup))

    def test_duos_moves_the_board_that_is_yours(self):
        """Catches: the teammate's board rearranged when it enters first, or an unknown order of entering lost."""
        boards = [Warband(name, 1, [Slot("Big"), Slot("Small")]) for name in ("mate", "you", "b1", "b2")]
        setup = DuosSetup(solo().minions, tuple(boards[:2]), tuple(boards[2:]), order_known_b=True)
        moved = rearranged(setup, (1, 0), mine=1)
        self.assertEqual([[s.minion for s in w.slots] for w in moved.team_a], [["Big", "Small"], ["Small", "Big"]])
        self.assertFalse(moved.order_known_a)
        tally = fight_order(setup, (1, 0), 40, 1, mine=1)
        self.assertEqual(tally.battles, 40)
        self.assertEqual(tally.dealt > 0, tally.wins > 0)

    def test_tally_matches_the_battles(self):
        """Catches: wins and losses swapped, damage of lost battles counted as dealt; of several boards, one fought more
        often than another, the same one favoured whenever the battles don't divide, two boards' results mixed up."""
        stats, tally = simulate(solo(), 200, seed=3), fight_order(solo(), (0, 1, 2), 200, 3)
        self.assertEqual((tally.wins, tally.ties, tally.losses), (stats.wins_a, stats.ties, stats.wins_b))
        self.assertEqual((tally.dealt, tally.taken), (stats.damage_a, stats.damage_b))
        both, apart = two_boards(PanelSetup), two_boards(EachBoard)
        tally = fight_order(both, (0, 1, 2), 40, 1)
        self.assertEqual((tally.wins, tally.losses), (20, 20))
        self.assertEqual({fight_order(both, (0, 1, 2), 5, seed).wins for seed in range(20)}, {2, 3})
        self.assertEqual([fight_order(apart, (board, (2, 1, 0)), 10, 1).wins for board in (0, 1)], [10, 0])

    def test_identical_minions_are_recognised_by_everything_on_them(self):
        """Catches: two copies with different stats treated as one, or equal ones as different."""
        board = Warband("you", 1, [Slot("Big", keywords=["taunt", "reborn"]), Slot("Big", keywords=["reborn", "taunt"]),
                                   Slot("Big", attack=9, keywords=["taunt", "reborn"])])
        one, two, three = marks(FightSetup({}, board, board))
        self.assertEqual(one, two)
        self.assertNotEqual(one, three)


class CrewTests(unittest.TestCase):
    """Each starts one or two real helpers (about 0.2 s each): the pipes and the start flag can't be tested without."""

    def test_helpers_give_what_this_program_gives_and_end_with_the_crew(self):
        """Catches: answers lost, doubled or booked on another order; a helper left running after the search."""
        setup = solo()
        with Crew(setup, helpers=2) as crew:
            self.assertEqual((len(crew.helpers), crew.problem), (2, ""))
            running = [helper.process for helper in crew.helpers]
            self.assertEqual(added(crew.fight(JOBS)), here(setup))
        self.assertEqual([process.returncode for process in running], [0, 0])   # ended by themselves, not killed

    def test_a_helper_that_dies_loses_nothing(self):
        """Catches: its batches forgotten or counted twice; a search that stops or hangs."""
        setup = solo()
        with Crew(setup, helpers=2) as crew:
            answers = crew.fight(JOBS)
            got = [next(answers)]
            crew.helpers[0].process.kill()
            got += answers
            self.assertEqual(added(got), here(setup))
            self.assertEqual(len(crew.helpers), 1)
            crew.helpers[0].process.kill()
            self.assertEqual(added(crew.fight(JOBS)), here(setup))   # none left: fought here
            self.assertEqual(crew.helpers, [])

    def test_effect_files_are_loaded_by_the_helper(self):
        """Catches: functions sent through the pipe (they can't be), a fight without its effect files, a print
        in an effect file garbling the answers."""
        with tempfile.TemporaryDirectory() as folder:
            effects = Path(folder) / "effects"
            effects.mkdir()
            (effects / "loud.py").write_text("print('hello')\n\ndef run(ctx):\n    print('loud')\n")
            setup = solo(scripts={"loud": Script("loud", "", lambda ctx: None)})
            with mock.patch.dict("os.environ", {"AUTOBATTLE_CARD_DATA_DIR": folder}), Crew(setup, helpers=1) as crew:
                self.assertEqual(crew.problem, "")
                self.assertEqual(added(crew.fight(JOBS)), here(solo()))
                several = two_boards(PanelSetup, scripts=setup.scripts)     # kept once, sent without them
                self.assertTrue(several.scripts and not several.fights[0].scripts)
                with Crew(several, helpers=1) as others:
                    self.assertEqual(others.problem, "")
                    self.assertEqual(added(others.fight(JOBS)), here(two_boards(PanelSetup)))
            missing = solo(scripts={"gone": Script("gone", "", lambda ctx: None)})
            with Crew(missing, helpers=1) as crew:
                self.assertEqual(crew.helpers, [])
                self.assertIn("gone", crew.problem)

    def test_no_helper_can_start(self):
        """Catches: no answer at all where a second copy of the program can't run."""
        with mock.patch.object(compat, "own_program", return_value={"args": ["/no/such/program"]}):
            with Crew(solo(), helpers=2) as crew:
                self.assertEqual(crew.helpers, [])
                self.assertTrue(crew.problem)
                self.assertEqual(added(crew.fight(JOBS)), here(solo()))
            with mock.patch("builtins.print"):
                self.assertEqual(order_crew.check_main([]), 1)   # the builds' check must not be fooled by that

    def test_a_helper_loads_no_window_code(self):
        """Catches: a Dock icon or a crash window per helper, from importing the window toolkit."""
        code = ("import sys, autobattle.order_crew, autobattle.best_order; "
                "sys.exit(any(name.split('.')[0] in ('tkinter', '_tkinter') for name in sys.modules))")
        self.assertEqual(subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, timeout=60).returncode, 0)

    def test_the_start_flags(self):
        """Catches: a helper opening the app's window instead (entry.py spells the flags itself)."""
        with mock.patch.object(order_crew, "helper_main", return_value=0) as helper, \
                mock.patch.object(order_crew, "check_main", return_value=0) as check:
            entry.run([order_crew.HELPER_FLAG])
            helper.assert_called_once_with()
            entry.run([order_crew.CHECK_FLAG, "out.txt"])
            check.assert_called_once_with(["out.txt"])

    def test_cores_left_for_the_game(self):
        self.assertEqual([helper_count(n) for n in (1, 2, 8, 10, 64)], [1, 1, 4, 5, 6])


class BestOrderTests(unittest.TestCase):
    def test_a_whole_small_search_and_stopping_it(self):
        """Catches: a search that can't be stopped, or an empty board that crashes it."""
        with mock.patch.multiple(order_crew, affordable=lambda *_: (600, 60)):
            views = list(best_orders(solo(), seed=1, helpers=0))
            self.assertTrue(views[-1].finished)
            self.assertEqual(views[-1].orders, 6)
            stopped = iter([False, False, True])
            self.assertEqual(len(list(best_orders(solo(), seed=1, helpers=0, stop=lambda: next(stopped)))), 2)
        empty = solo()
        empty.warband_a.slots.clear()
        with self.assertRaisesRegex(DataError, "no minions"):
            list(best_orders(empty, helpers=0))

    def test_the_chosen_fight_is_found_in_its_file(self):
        """Catches: another fight searched than the one chosen; a wrong turn giving a crash instead of a sentence."""
        with tempfile.TemporaryDirectory() as folder:
            path, card_file = fake_file(folder), Path(folder) / "cards.json"
            card_file.write_text(json.dumps(TEXT_CARDS))
            data = (load_cards(card_file), {}, {TEXT_CARDS[0]["id"]: "missing"})
            fight = best_order.find_fight(path, (1, 2), load=lambda: data)
            self.assertIn("turn", fight.label)
            self.assertTrue(best_order.your_cards(fight))
            self.assertTrue(all(card.card_id for card in best_order.your_cards(fight)))
            self.assertIn("(missing)", " ".join(fight.rough))
            with self.assertRaisesRegex(DataError, "both boards"):
                best_order.find_fight(path, (9, 9), load=lambda: data)
            # The overlay's key carries the fight's start time: a log that started over is another fight.
            time = best_order.read_replay(path).fights[1].combat.time
            self.assertTrue(best_order.find_fight(path, (1, 2, time), load=lambda: data).label)
            with self.assertRaisesRegex(DataError, "no longer in the game's log"):
                best_order.find_fight(path, (1, 2, "00:00:00.0"), load=lambda: data)

    def test_the_question_keeps_the_last_view(self):
        """Catches: a stopped search that shows nothing, or is called finished."""
        seen = []

        def orders(setup, mine, stop):
            for done in range(3):
                if stop():
                    return
                yield View(done, 3, 24)
                seen.append(done)
                question.stop()
        question = best_order.Search("p", (1, 1), find=lambda path, key: best_order.Fight(None), orders=orders)
        question.run()
        self.assertEqual((seen, question.view.done, question.finished), ([0], 0, False))


if __name__ == "__main__":
    unittest.main()
