"""The game watcher, its overlay rule and the saved settings: no window, fake program lists."""

import unittest

from autobattle import settings
from autobattle.hearthstone_watch import AutoOverlay, game_running, program_names
from tests.helpers import TempFolderCase

PS = "/sbin/launchd\n/Applications/Hearthstone/Hearthstone.app/Contents/MacOS/Hearthstone\n/usr/bin/some tool\n"
TASKLIST = '"System","4","Services","0","144 K"\n"Hearthstone.exe","812","Console","1","900,000 K"\n'


class ReadingTheList(unittest.TestCase):
    def test_both_system_formats_give_plain_names(self):
        """Catches: the Mac path or the Windows CSV quoting hiding the game's name."""
        self.assertIn("hearthstone", program_names(PS, windows=False))
        self.assertIn("some tool", program_names(PS, windows=False))
        self.assertIn("hearthstone.exe", program_names(TASKLIST, windows=True))
        self.assertEqual(program_names("", windows=True), [])

    def test_only_the_game_itself_counts(self):
        """Catches: a helper program with the game's name in it (a deck tracker) opening the overlay."""
        self.assertTrue(game_running(lambda: PS, windows=False))
        self.assertTrue(game_running(lambda: TASKLIST, windows=True))
        self.assertFalse(game_running(lambda: "/Applications/Hearthstone Deck Tracker.app/Contents/MacOS/Hearthstone Deck Tracker\n",
                                      windows=False))
        self.assertFalse(game_running(lambda: '"hearthstone_helper.exe","1","Console","1","1 K"\n', windows=True))

    def test_an_unreadable_list_is_not_an_answer(self):
        """Catches: a failed look being taken as 'the game quit'."""
        self.assertIsNone(game_running(lambda: None))


class Rule(unittest.TestCase):
    def setUp(self):
        self.on, self.game, self.open_now, self.log = True, False, False, []
        self.rule = AutoOverlay(lambda: self.on, lambda: self.game, lambda: self.open_now, self.open, self.close)

    def open(self):
        self.open_now = True
        self.log.append("open")

    def close(self):
        self.open_now = False
        self.log.append("close")

    def looks(self, *states):
        for state in states:
            self.game = state
            self.rule.check()
        return self.log

    def test_opens_when_the_game_starts_and_closes_when_it_quits(self):
        """Catches: the overlay opened every look, or left open after the game quit."""
        self.assertEqual(self.looks(False, True, True, True, False, False), ["open", "close"])

    def test_a_game_already_running_at_the_first_look_opens_it(self):
        """Catches: the overlay waiting for a 'start' that was missed because the app started second."""
        self.assertEqual(self.looks(True), ["open"])

    def test_closed_by_hand_stays_closed_until_the_game_next_starts(self):
        """Catches: the overlay coming back a few seconds after the user closed it."""
        self.looks(True)
        self.open_now = False                        # the user closes it
        self.assertEqual(self.looks(True, True), ["open"])
        self.assertEqual(self.looks(False, True), ["open", "open"])

    def test_the_switch_off_does_nothing_and_on_while_running_opens(self):
        """Catches: the switch not stopping the opening, or turning it on mid-game being ignored."""
        self.on = False
        self.assertEqual(self.looks(False, True, False), [])
        self.game, self.on = True, True
        self.rule.check()
        self.assertEqual(self.log, ["open"])

    def test_a_failed_look_changes_nothing(self):
        """Catches: one failed look closing the overlay, or opening it again later."""
        self.looks(True)
        self.game = None
        self.rule.check()
        self.game = True
        self.rule.check()
        self.assertEqual(self.log, ["open"])

    def test_an_overlay_opened_by_hand_is_not_closed_by_the_game_starting(self):
        """Catches: opening twice when the user was quicker than the watcher."""
        self.open_now = True
        self.assertEqual(self.looks(True), [])


class SavedSettings(TempFolderCase):
    def path(self):
        return self.tmp / "app-state" / "settings.json"

    def test_defaults_then_saved_choice_then_bad_file(self):
        """Catches: auto-open off on first start, a choice not surviving a restart, or an odd file
        (garbage, wrong type) stopping the app."""
        self.assertTrue(settings.Settings(self.path()).get(settings.AUTO_OPEN_OVERLAY))
        first = settings.Settings(self.path())
        first.set(settings.AUTO_OPEN_OVERLAY, False)
        self.assertFalse(settings.Settings(self.path()).get(settings.AUTO_OPEN_OVERLAY))
        self.path().write_text("not json")
        self.assertTrue(settings.Settings(self.path()).get(settings.AUTO_OPEN_OVERLAY))
        self.path().write_text('{"auto_open_overlay": 0}')
        self.assertTrue(settings.Settings(self.path()).get(settings.AUTO_OPEN_OVERLAY))

    def test_best_order_in_the_overlay_is_off_until_switched_on_and_kept(self):
        """Catches: the best-order search running for someone who never chose it, or the choice not kept."""
        self.assertFalse(settings.Settings(self.path()).get(settings.BEST_ORDER_IN_OVERLAY))
        settings.Settings(self.path()).set(settings.BEST_ORDER_IN_OVERLAY, True)
        again = settings.Settings(self.path())
        self.assertTrue(again.get(settings.BEST_ORDER_IN_OVERLAY))
        self.assertTrue(again.get(settings.AUTO_OPEN_OVERLAY))

    def test_the_table_copy_format_is_one_of_its_choices(self):
        """Catches: a format no copy knows (an old or hand-edited file) breaking every table copy, or a choice
        not kept."""
        self.assertEqual(settings.Settings(self.path()).get(settings.TABLE_COPY_FORMAT), "document")
        settings.Settings(self.path()).set(settings.TABLE_COPY_FORMAT, "email")
        self.assertEqual(settings.Settings(self.path()).get(settings.TABLE_COPY_FORMAT), "email")
        self.path().write_text('{"table_copy_format": "fax"}')
        self.assertEqual(settings.Settings(self.path()).get(settings.TABLE_COPY_FORMAT), "document")
        with self.assertRaises(ValueError):
            settings.Settings(self.path()).set(settings.TABLE_COPY_FORMAT, "fax")

    def test_an_unwritable_place_does_not_raise(self):
        """Catches: a read-only data folder crashing the menu click."""
        blocked = self.tmp / "file"
        blocked.write_text("x")
        choice = settings.Settings(blocked / "settings.json")
        choice.set(settings.AUTO_OPEN_OVERLAY, False)
        self.assertFalse(choice.get(settings.AUTO_OPEN_OVERLAY))


if __name__ == "__main__":
    unittest.main()
