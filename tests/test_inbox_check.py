"""The inbox check: an exported fake game is rebuilt and its real results compared."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from autobattle.card_file import load_cards
from autobattle.export_game import export_game
from tests.test_game_story import story_log
from tools import inbox_check as ic
from tools import workspace_logs

CARDS = [{"id": "FAKE_1", "name": "Pebble", "type": "MINION", "techLevel": 1, "attack": 3, "health": 4},
         {"id": "FAKE_9", "name": "Thorn", "type": "MINION", "techLevel": 1, "attack": 2, "health": 2}]


class InboxTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        workspace = mock.patch.object(workspace_logs, "ROOT", self.folder)   # the tool reads nothing outside it
        workspace.start()
        self.addCleanup(workspace.stop)
        game = self.folder / "S" / "Power.log"
        game.parent.mkdir()
        lines = ["D 00:00:00.0000000 GameState.DebugPrintGame() - GameType=GT_BATTLEGROUNDS",
                 *[l for l in story_log() if "DebugPrintGame" not in l]]
        game.write_text("\n".join(lines) + "\n")
        self.inbox = self.folder / "inbox"
        export_game(game, self.inbox)
        (self.inbox / ".hidden").write_text("x")
        cards = self.folder / "cards.json"
        cards.write_text(json.dumps(CARDS))
        self.cards = load_cards(cards)

    def check(self, real=None):
        """The two combats of the made-up game; real: replaces the results read from the log."""
        path = ic.inbox_files(self.inbox)[0]
        if real is None:
            return ic.check_file(path, self.cards, {}, runs=20)
        original = ic.read_replay

        def changed(path):
            replay = original(path)
            for fight in replay.fights:
                result, damage = real.get((fight.combat.game, fight.combat.number), ("", 0))
                fight.turn.result, fight.turn.damage = result, damage
            return replay
        ic.read_replay = changed
        try:
            return ic.check_file(path, self.cards, {}, runs=20)
        finally:
            ic.read_replay = original

    def test_each_combat_is_simulated_and_checked_for_possibility(self):
        """Catches: a file skipped, the real result missed or attached to the wrong combat, an
        impossible real result not flagged, a possible one flagged, odds shown again."""
        self.assertEqual(len(ic.inbox_files(self.inbox)), 1)   # the hidden file is skipped
        # The simulator always wins this fight by 3; the made-up log says 5 (and a loss in fight 2).
        first, second = self.check()
        self.assertEqual((first.actual, first.actual_damage), ("won", 5))
        self.assertEqual(second.actual, "lost")
        # Right winner, other damage: not possible. Same damage: possible. A tie nobody saw: flagged.
        self.assertTrue(first.flagged())
        good, tie = self.check({(1, 1): ("won", 3), (1, 2): ("tie", 0)})
        self.assertTrue(good.possible)
        self.assertFalse(good.flagged())
        self.assertIn("possible", good.line())
        self.assertTrue(tie.flagged())
        self.assertIn("NOT SEEN in 20 runs", tie.line())
        text = "\n".join([good.line(), tie.line(), *ic.summary([good, tie])])
        self.assertIn("NOT SEEN: 1.", text)
        for words in ("%", "chance", "UNLIKELY", "Average"):
            self.assertNotIn(words, text)

    def test_unknown_real_result_is_not_called_possible(self):
        """Catches: a combat whose result the log never showed counted as possible or flagged."""
        unknown, _ = self.check({})
        self.assertIsNone(unknown.possible)
        self.assertFalse(unknown.flagged())
        self.assertIn("unknown", unknown.line())

    def test_combat_with_unknown_cards_is_reported_not_fatal(self):
        """Catches: one unmatched card stopping the whole check."""
        checks = ic.check_file(ic.inbox_files(self.inbox)[0], {}, {}, runs=5)
        self.assertEqual(len(checks), 2)
        self.assertTrue(all(not c.runs and c.note for c in checks))
        self.assertIn("not simulated", checks[0].line())

    def test_main_with_an_empty_inbox_says_so(self):
        """Catches: a crash when there is nothing to check."""
        self.assertEqual(ic.main(["--inbox", str(self.folder / "empty")]), 0)


if __name__ == "__main__":
    unittest.main()
