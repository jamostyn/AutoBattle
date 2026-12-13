"""The Back / Forward list (autobattle/history.py): no window."""

import subprocess
import sys
import unittest

from autobattle import compat
from autobattle.history import History


def walked(*places):
    history = History()
    for place in places:
        history.visit(place)
    return history


class HistoryTest(unittest.TestCase):
    def test_nothing_recorded_means_nowhere_to_go(self):
        history = History()
        self.assertIsNone(history.current)
        self.assertFalse(history.can_back())
        self.assertFalse(history.can_forward())
        self.assertIsNone(history.back())
        self.assertIsNone(history.forward())

    def test_back_and_forward_retrace_the_steps(self):
        history = walked("a", "b", "c")
        self.assertEqual(history.back(), "b")
        self.assertEqual(history.back(), "a")
        self.assertIsNone(history.back())
        self.assertEqual(history.current, "a")
        self.assertEqual(history.forward(), "b")
        self.assertEqual(history.forward(), "c")
        self.assertIsNone(history.forward())

    def test_a_new_step_after_back_drops_forward(self):
        history = walked("a", "b", "c")
        history.back()
        history.back()
        history.visit("d")
        self.assertFalse(history.can_forward())
        self.assertEqual(history.places, ["a", "d"])
        self.assertEqual(history.back(), "a")

    def test_the_place_already_shown_is_not_recorded_again(self):
        history = walked("a")
        self.assertFalse(history.visit("a"))
        history.visit("b")
        history.back()
        self.assertFalse(history.visit("a"))
        self.assertTrue(history.can_forward())   # a repeat did not drop Forward
        self.assertEqual(history.places, ["a", "b"])

    def test_nothing_is_recorded_while_quiet(self):
        history = walked("a")
        with history.quiet():
            self.assertFalse(history.visit("b"))
            with history.quiet():
                history.visit("c")
            history.visit("d")
        self.assertEqual(history.places, ["a"])
        self.assertTrue(history.visit("e"))

    def test_hush_lasts_until_it_is_lifted_as_often_as_it_was_set(self):
        history = walked("a")
        history.hush()
        history.hush()
        history.unhush()
        self.assertFalse(history.visit("b"))
        history.unhush()
        history.unhush()   # one too many changes nothing
        self.assertTrue(history.visit("b"))

    def test_quiet_ends_even_after_an_error(self):
        history = walked("a")
        with self.assertRaises(ValueError):
            with history.quiet():
                raise ValueError
        self.assertTrue(history.visit("b"))

    def test_places_that_no_longer_exist_are_skipped(self):
        history = walked("a", "gone", "c", "d")
        alive = lambda place: place != "gone"
        history.back(alive)                       # d -> c
        self.assertEqual(history.back(alive), "a")
        self.assertEqual(history.forward(alive), "c")
        self.assertFalse(history.can_back(lambda place: place == "nowhere"))

    def test_no_valid_place_means_no_move_and_a_greyed_button(self):
        history = walked("a", "gone", "c")
        alive = lambda place: place != "gone" and place != "a"
        self.assertFalse(history.can_back(alive))
        self.assertIsNone(history.back(alive))
        self.assertEqual(history.current, "c")

    def test_a_skipped_place_equal_to_the_one_shown_is_not_a_step(self):
        history = walked("a", "b", "a")
        self.assertEqual(history.back(), "b")
        history = walked("a", "b", "a")
        self.assertFalse(history.can_back(lambda place: place != "b"))

    def test_the_oldest_places_are_forgotten_past_the_limit(self):
        history = History(limit=3)
        for place in "abcd":
            history.visit(place)
        self.assertEqual(history.places, ["b", "c", "d"])
        self.assertEqual(history.back(), "c")


class BurstTest(unittest.TestCase):
    def test_picks_of_one_group_close_together_are_one_step(self):
        history = History()
        history.visit("tab", now=0)
        for i, place in enumerate(["a", "b", "c"], 1):
            history.visit(place, group="list", now=i * 0.5)
        self.assertEqual(history.places, ["tab", "c"])

    def test_a_pause_a_new_group_or_a_move_starts_a_new_step(self):
        history = History()
        history.visit("a", group="list", now=0)
        history.visit("b", group="list", now=5)       # a pause
        history.visit("c", group="other", now=5.5)     # another group
        history.visit("d", group="other", now=5.8)     # replaces c
        history.visit("e", now=5.9)                     # no group: always a step
        self.assertEqual(history.places, ["a", "b", "d", "e"])
        history.back()
        history.visit("f", group="list", now=6)         # a move ended the burst, and Forward is dropped
        self.assertEqual(history.places, ["a", "b", "d", "f"])

    def test_a_burst_that_ends_where_it_began_leaves_no_step(self):
        history = History()
        history.visit("a", now=0)
        history.visit("b", group="list", now=0.1)
        history.visit("a", group="list", now=0.2)
        self.assertEqual(history.places, ["a"])
        self.assertFalse(history.can_back())


class PartsTest(unittest.TestCase):
    def test_the_history_has_no_window_code(self):
        done = subprocess.run([sys.executable, "-c", "import sys, autobattle.history; "
                               "sys.exit('tkinter' in sys.modules)"], capture_output=True)
        self.assertEqual(done.returncode, 0)

    def test_shortcut_keys_per_system(self):
        self.assertEqual(compat.navigation_keys(True), ("<Command-bracketleft>", "<Command-bracketright>"))
        self.assertEqual(compat.navigation_keys(False), ("<Alt-Left>", "<Alt-Right>"))


if __name__ == "__main__":
    unittest.main()
