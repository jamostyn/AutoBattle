"""Saving an anonymous test copy of a game log (made-up logs only)."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path

from autobattle.export_game import export_game, export_name, main
from autobattle.game_log import read_combats
from autobattle.models import DataError
from tests.test_import import P, SHADOW, fake_log

NAMES = ("FakeMe", "FakeFirst", "FakeOther", "FakeStale")


class ExportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.log = self.folder / "Session1" / "Power.log"
        self.log.parent.mkdir()
        # Noise the copy must drop, and the same player named two ways (BattleTag, then short form).
        noise = [f"{SHADOW}TAG_CHANGE Entity=FakeMe#1 tag=ATK value=5",
                 "D 00:00:00.0000000 GameState.DebugPrintOptions() - id=1 FakeMe#1",
                 f"{P}TAG_CHANGE Entity=FakeMe tag=SOMETHING value=1 ",
                 f"{P}BLOCK_START BlockType=TRIGGER Entity=FakeMe EffectCardId=x"]
        lines = fake_log().splitlines()
        self.log.write_text("\n".join(lines[:12] + noise + lines[12:]) + "\n")
        self.out = self.folder / "exports"

    def test_copy_is_smaller_and_reads_the_same(self):
        """Catches: lines the reader needs dropped (different combats, gems, boards),
        repeated PowerTaskList lines kept, a second export not replacing the first."""
        done = export_game(self.log, self.out)
        self.assertEqual(done.path.parent, self.out)
        self.assertRegex(done.path.name, r"^\d{4}-\d\d-\d\d_[0-9a-f]{6}\.log$")
        self.assertEqual(done.path.name, export_name(self.log))
        self.assertEqual(read_combats(done.path)[0], read_combats(self.log)[0])
        text = done.path.read_text()
        self.assertNotIn("PowerTaskList", text)
        self.assertNotIn("DebugPrintOptions", text)
        self.assertLess(done.lines_kept, done.lines_in)
        self.assertEqual(done.games, 1)
        export_game(self.log, self.out)
        self.assertEqual(len(list(self.out.iterdir())), 1)

    def test_game_type_written_after_the_game_starts(self):
        """Catches: the owner's "No Battlegrounds game ... nothing to save" — the real
        game writes CREATE_GAME and its setup BEFORE the GameType line, and the
        first game of a log was dropped with all its setup lines."""
        lines = fake_log().splitlines()
        real_order = lines[2:5] + lines[0:2] + lines[5:]   # CREATE_GAME first, GameType later
        self.log.write_text("\n".join(real_order) + "\n")
        done = export_game(self.log, self.out)
        self.assertEqual(done.games, 1)
        self.assertEqual(read_combats(done.path)[0], read_combats(self.log)[0])
        self.assertIn("CREATE_GAME", done.path.read_text())

    def test_names_and_accounts_are_replaced(self):
        """Catches: a BattleTag, its short form, an opponent seen only in events, or an
        account number left in the copy; a real account turned into the game's own (the
        reader finds you by it)."""
        text = export_game(self.log, self.out).path.read_text()
        for name in NAMES:
            self.assertNotIn(name, text)
        self.assertIn("PlayerName=Player1", text)
        self.assertIn("Entity=Player1 tag=SOMETHING", text)       # short form: same label as the tag
        self.assertNotIn("#1", text)
        self.assertIn("GameAccountId=[hi=1 lo=0]", text)
        self.assertIn("GameAccountId=[hi=0 lo=0]", text)
        self.assertNotIn("lo=4", text)

    def test_refuses_when_a_short_name_may_remain(self):
        """Catches: a copy saved although a short player name still stands in a line."""
        text = self.log.read_text().replace("FakeMe#1", "Bo").replace("Entity=FakeMe ", "Entity=Bo ")
        self.log.write_text(text + f"{P}META_DATA - note Bo wrote this\n")
        with self.assertRaises(DataError):
            export_game(self.log, self.out)
        self.assertFalse(self.out.exists() and list(self.out.iterdir()))

    def test_log_without_a_battlegrounds_game_is_refused(self):
        """Catches: an empty copy saved for another game mode."""
        self.log.write_text(fake_log("GT_RANKED"))
        with self.assertRaises(DataError):
            export_game(self.log, self.out)
        self.assertEqual(list(self.out.glob("*.log")), [])

    def test_command_line_picks_newest_a_session_or_a_file(self):
        """Catches: the command ignoring the choice, listing wrong, or hiding errors."""
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            other = self.folder / "Session2" / "Power.log"
            other.parent.mkdir()
            other.write_text(fake_log())
            os.utime(other, (1000, 1000))
            logs = [self.log, other]
            self.assertEqual(main([], logs, self.out), 0)
            self.assertEqual([p.name for p in self.out.iterdir()], [export_name(self.log)])
            self.assertEqual(main(["Session2"], logs, self.out), 0)
            self.assertEqual(len(list(self.out.iterdir())), 2)
            self.assertEqual(main([str(other)], logs, self.out), 0)
            self.assertEqual(main(["nothing like it"], logs, self.out), 1)
            self.assertEqual(main(["--list"], logs, self.out), 0)


if __name__ == "__main__":
    unittest.main()
