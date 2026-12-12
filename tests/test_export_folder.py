"""Where test copies go: the saved choice, the defaults, --out, and a bad folder (temp folders only)."""

import contextlib
import io
import os
import stat
import tempfile
import unittest
from pathlib import Path

from autobattle import export_folder
from autobattle.export_game import export_game, export_name, main
from autobattle.models import DataError
from tests.test_import import fake_log


class FolderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.pointer = self.root / "pointer.json"
        self.where = dict(inbox=self.root / "project" / "inbox", data=self.root / "data")

    def test_default_is_the_project_inbox_from_source_and_exports_when_installed(self):
        """Catches: the source default not being inbox/, or the installed app guessing a workspace."""
        self.assertEqual(export_folder.resolve(self.pointer, frozen=False, **self.where),
                         (self.where["inbox"], "project inbox"))
        self.assertEqual(export_folder.resolve(self.pointer, frozen=True, **self.where),
                         (self.where["data"] / "exports", "data folder"))
        self.assertEqual(export_folder.PROJECT_INBOX, Path(__file__).resolve().parent.parent / "inbox")

    def test_a_default_folder_is_made_on_first_use(self):
        """Catches: the first copy failing because inbox/ or exports/ does not exist yet."""
        made = export_folder.export_folder(self.pointer, frozen=False, **self.where)
        self.assertTrue(made.is_dir())

    def test_saved_choice_wins_and_keeps_the_data_folder_choice(self):
        """Catches: the choice ignored, or saving it wiping the data folder choice in the same file."""
        from autobattle import data_folder
        mine = self.root / "mine"
        mine.mkdir()
        data_folder.save_choice(self.root / "d", self.pointer)
        export_folder.save_choice(mine, self.pointer)
        self.assertEqual(export_folder.resolve(self.pointer, frozen=False, **self.where), (mine, "saved choice"))
        self.assertEqual(data_folder.saved_folder(self.pointer), self.root / "d")

    def test_a_missing_chosen_folder_is_reported_not_recreated(self):
        """Catches: a vanished chosen folder silently re-made, or a vague message."""
        with self.assertRaises(DataError) as seen:
            export_folder.save_choice(self.root / "gone", self.pointer)
        self.assertIn("does not exist", str(seen.exception))
        mine = self.root / "mine"
        mine.mkdir()
        export_folder.save_choice(mine, self.pointer)
        mine.rmdir()
        with self.assertRaises(DataError) as seen:
            export_folder.export_folder(self.pointer, frozen=False, **self.where)
        self.assertIn(str(mine), str(seen.exception))
        self.assertFalse(mine.exists())

    def test_a_file_or_unwritable_folder_is_reported(self):
        """Catches: a file taken for a folder, or a read-only folder failing with a raw error."""
        plain = self.root / "plain"
        plain.write_text("x")
        with self.assertRaises(DataError) as seen:
            export_folder.check(plain)
        self.assertIn("is a file", str(seen.exception))
        locked = self.root / "locked"
        locked.mkdir()
        locked.chmod(stat.S_IREAD | stat.S_IEXEC)
        self.addCleanup(locked.chmod, stat.S_IRWXU)
        if os.access(locked, os.W_OK):
            self.skipTest("this account can write to a read-only folder")
        with self.assertRaises(DataError) as seen:
            export_folder.check(locked)
        self.assertIn("cannot be written", str(seen.exception))

    def test_each_reset_clears_only_its_own_choice_and_is_harmless_when_unset(self):
        """Catches: a reset also wiping the other folder's choice, or failing when nothing is set."""
        from autobattle import data_folder
        export_folder.clear_choice(self.pointer)    # nothing saved, no file: harmless
        data_folder.clear_choice(self.pointer)
        self.assertFalse(self.pointer.exists())
        mine, data = self.root / "mine", self.root / "d"
        mine.mkdir()
        data_folder.save_choice(data, self.pointer)
        export_folder.save_choice(mine, self.pointer)
        export_folder.clear_choice(self.pointer)
        self.assertIsNone(export_folder.saved_folder(self.pointer))
        self.assertEqual(data_folder.saved_folder(self.pointer), data)
        export_folder.save_choice(mine, self.pointer)
        data_folder.clear_choice(self.pointer)
        self.assertIsNone(data_folder.saved_folder(self.pointer))
        self.assertEqual(export_folder.saved_folder(self.pointer), mine)
        self.assertTrue(data.is_dir() and mine.is_dir())   # no folder removed
        data_folder.clear_choice(self.pointer)   # again: harmless
        export_folder.clear_choice(self.pointer)
        export_folder.clear_choice(self.pointer)
        self.assertIsNone(export_folder.saved_folder(self.pointer))

    def test_installed_app_offers_once_until_a_folder_is_chosen(self):
        """Catches: the offer shown in source mode, repeated, or after a folder was chosen."""
        self.assertFalse(export_folder.offer_due(self.pointer, frozen=False))
        self.assertTrue(export_folder.offer_due(self.pointer, frozen=True))
        export_folder.mark_offered(self.pointer)
        self.assertFalse(export_folder.offer_due(self.pointer, frozen=True))


class ExportToFolderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.log = self.root / "S1" / "Power.log"
        self.log.parent.mkdir()
        self.log.write_text(fake_log())

    def test_export_game_without_a_folder_uses_the_setting(self):
        """Catches: export_game still writing to the old fixed exports folder."""
        mine = self.root / "mine"
        mine.mkdir()
        from unittest import mock
        with mock.patch.object(export_folder, "export_folder", return_value=mine):
            done = export_game(self.log)
        self.assertEqual(done.path, mine / export_name(self.log))

    def test_command_line_out_wins_and_a_bad_out_is_a_clear_message(self):
        """Catches: --out ignored, a missing --out folder created or crashing, or its value taken as the log."""
        out = self.root / "out"
        out.mkdir()
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(main(["--out", str(out)], [self.log]), 0)
        self.assertEqual([p.name for p in out.iterdir()], [export_name(self.log)])
        self.assertIn(str(out), printed.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as problem:
            self.assertEqual(main(["--out", str(self.root / "nope")], [self.log]), 1)
            self.assertEqual(main(["--out"], [self.log]), 1)
        self.assertIn("does not exist", problem.getvalue())
        self.assertFalse((self.root / "nope").exists())


if __name__ == "__main__":
    unittest.main()
