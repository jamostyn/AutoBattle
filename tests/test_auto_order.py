"""The best order shown inside the overlay: what a finished search is turned into, the words, and the one search
at a time that follows the newest fight. No window, no real search or helper."""

import time
import unittest

from autobattle import order_text
from autobattle.best_order import ALREADY_BEST, BETTER, NO_MATTER, Fight, answer_of
from autobattle.gui.auto_order import DONE, FAILED, IDLE, WORKING, AutoOrder, order_lines
from autobattle.order_search import Row, Tally, View
from tests.test_order_crew import solo


def tally(wins, losses, dealt=0, taken=0):
    return Tally(wins=wins, losses=losses, dealt=dealt, taken=taken)


def finished(**options):
    played = Row((0, 1, 2), tally(50, 50), 2)
    best = Row((2, 0, 1), tally(60, 40), 1)
    return View(1000, 1000, 6, [best, played], played, finished=True, fresh=True, **options)


class AnswerTests(unittest.TestCase):
    def test_better_order_gives_minions_in_that_order_the_moved_ones_and_the_win_chance_gain(self):
        # Catches: the minions in the order played instead of the best, the wrong minions marked as moved, a gain
        # taken the wrong way round, or one that isn't the win chance.
        answer = answer_of(Fight(solo()), finished())
        self.assertEqual(answer.kind, BETTER)
        self.assertEqual([card.name for card in answer.cards], ["Small", "Big", "Mid"])
        self.assertEqual(answer.moved, (0,))
        self.assertEqual(answer.gain, "+10.00 pts win chance")

    def test_already_best_no_difference_and_unfinished(self):
        # Catches: telling the player to rearrange when the order played is as good as any, or an answer from a
        # search that has not finished.
        self.assertEqual(answer_of(Fight(solo()), finished(played_best=True)).kind, ALREADY_BEST)
        self.assertEqual(answer_of(Fight(solo()), finished(no_difference=True)).kind, NO_MATTER)
        view = finished()
        view.finished = False
        self.assertIsNone(answer_of(Fight(solo()), view))

    def test_equal_win_chance_says_the_damage_change(self):
        # Catches: "+0.00 pts win chance" shown as the improvement.
        best, played = Row((1, 0, 2), tally(50, 50, 500, 100)), Row((0, 1, 2), tally(50, 50, 100, 100))
        self.assertEqual(order_text.gain_text(best, played), "+4.00 damage")


class FakeSearch:
    made = []

    def __init__(self, path, key, ends=True, fail=False):
        self.path, self.key, self.fail = path, key, fail
        self.fight, self.view, self.finished, self.stopped = Fight(solo()), finished(), False, False
        FakeSearch.made.append(self)

    def run(self):
        if self.fail:
            raise ValueError("no such fight")
        self.finished = True

    def stop(self):
        self.stopped = True


def wait(auto):
    for _ in range(200):
        if auto.run.ended:
            return
        time.sleep(0.01)


class FollowTests(unittest.TestCase):
    def setUp(self):
        FakeSearch.made = []

    def test_searches_the_newest_fight_once_and_gives_the_answer(self):
        # Catches: a search per look instead of per fight, or no answer after it ends.
        auto = AutoOrder(search=FakeSearch)
        self.assertEqual(auto.state, IDLE)
        for _ in range(3):
            auto.follow("log", (1, 2, "t"), True)
        wait(auto)
        self.assertEqual((len(FakeSearch.made), auto.state), (1, DONE))
        self.assertEqual(auto.answer.kind, BETTER)

    def test_a_new_fight_stops_the_old_search_and_off_stops_everything(self):
        # Catches: two searches fighting at once, or the setting off still running one.
        auto = AutoOrder(search=FakeSearch)
        auto.follow("log", (1, 1, "t"), True)
        auto.follow("log", (1, 2, "u"), True)
        self.assertEqual([s.stopped for s in FakeSearch.made], [True, False])
        auto.follow("log", (1, 2, "u"), False)
        self.assertEqual((FakeSearch.made[1].stopped, auto.state, auto.answer), (True, IDLE, None))

    def test_no_fight_or_best_order_window_open_starts_nothing(self):
        # Catches: a second helper crew beside the open Best order window.
        auto = AutoOrder(search=FakeSearch)
        auto.follow("log", None, True)
        auto.follow("log", (1, 1, "t"), True, blocked=True)
        self.assertEqual((FakeSearch.made, auto.state), ([], IDLE))
        auto.follow("log", (1, 1, "t"), True)
        self.assertEqual(len(FakeSearch.made), 1)

    def test_a_failed_search_says_so_and_nothing_else(self):
        # Catches: an exception on the thread that leaves "working" for ever, or one that reaches the overlay.
        auto = AutoOrder(search=lambda path, key: FakeSearch(path, key, fail=True))
        auto.follow("log", (1, 1, "t"), True)
        wait(auto)
        self.assertEqual((auto.state, auto.answer), (FAILED, None))
        self.assertEqual(order_lines(FAILED, None), (order_text.FAILED, []))

    def test_lines(self):
        # Catches: wording swapped between states, or the moved marker on the wrong minion.
        answer = answer_of(Fight(solo()), finished())
        self.assertEqual(order_lines(WORKING, None), (order_text.WORKING, []))
        self.assertEqual(order_lines(DONE, answer),
                         ("Best order: +10.00 pts win chance (simulated)", [("Small", True), ("Big", False), ("Mid", False)]))
        self.assertEqual(order_lines(DONE, answer_of(Fight(solo()), finished(played_best=True)))[0], order_text.ALREADY_BEST)


if __name__ == "__main__":
    unittest.main()


class CopyMarkTests(unittest.TestCase):
    """Which copy of a minion that stands more than once is marked (no window, no stats shown anywhere)."""

    def test_only_a_minion_standing_more_than_once_is_marked_and_only_the_stronger_copy(self):
        """Catches (owner: "no stats ... only an indicator showing where the stronger copy goes"): a mark on a
        minion that stands once, on both copies, on the weaker one, or none when the copies' stats differ."""
        from autobattle.best_order import Card, EXTRA, STRONGER, copy_marks
        cards = [Card("Wolf", "W", 3, 3), Card("Ant", "A", 9, 9), Card("Wolf", "W", 5, 4), Card("Wolf", "W", 3, 3)]
        self.assertEqual(copy_marks(cards), ["", "", STRONGER, ""])
        self.assertEqual(copy_marks([Card("Wolf", "W", 3, 3), Card("Wolf", "W", 3, 3)]), ["", ""])     # identical: nothing
        self.assertEqual(copy_marks([Card("Wolf", "W", 3, 4), Card("Wolf", "W", 4, 3)]), ["", STRONGER])   # same total: attack
        self.assertEqual(copy_marks([Card("Wolf", "W", 3, 3), Card("Wolf", "W", 3, 3), Card("Wolf", "W", 3, 3)]), ["", "", ""])

    def test_extra_effects_are_marked_only_when_the_copies_are_otherwise_the_same(self):
        """Catches: effects listed on every minion (noise), or a copy with extras marked when its stats already
        tell it apart."""
        from autobattle.best_order import Card, EXTRA, STRONGER, copy_marks
        plain, taunt = Card("Wolf", "W", 3, 3), Card("Wolf", "W", 3, 3, ("taunt",))
        self.assertEqual(copy_marks([plain, taunt]), ["", EXTRA])
        self.assertEqual(copy_marks([taunt, Card("Wolf", "W", 3, 3, ("taunt",))]), ["", ""])
        self.assertEqual(copy_marks([plain, Card("Wolf", "W", 9, 9, ("taunt",))]), ["", STRONGER])

    def test_a_better_order_carries_a_mark_for_each_minion(self):
        """Catches: marks that don't line up with the minions of the best order."""
        answer = answer_of(Fight(solo()), finished())
        self.assertEqual(len(answer.marks), len(answer.cards))
