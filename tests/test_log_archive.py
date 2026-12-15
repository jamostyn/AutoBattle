"""Copies of the game's logs (the game deletes old ones), with made-up logs."""

import os
import tempfile
import unittest
from pathlib import Path

from autobattle.gui.log_saver import LogSaver
from autobattle.log_archive import (DROP, KEEP, all_logs, delete_dropped, load_decisions, save_logs,
                                    set_decision, still_there)
from autobattle.models import DataError


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.game = Path(folder.name) / "Logs"
        self.archive = Path(folder.name) / "data" / "logs"

    def log(self, session, text, when):
        path = self.game / session / "Power.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.utime(path, (when, when))
        return path

    def test_copies_grow_with_the_log_and_survive_its_deletion(self):
        """Catches: no copy, a copy not brought up to date as the game writes,
        re-copying an unchanged log, losing a deleted session, or listing a
        session twice or in the wrong order."""
        old = self.log("S1", "game one\n", 1000)
        new = self.log("S2", "game two\n", 2000)
        self.assertEqual(len(save_logs([new, old], self.archive)), 2)
        self.assertEqual((self.archive / "S1" / "Power.log").read_text(), "game one\n")
        with open(new, "a") as f:
            f.write("more\n")
        os.utime(new, (3000, 3000))
        self.assertEqual(save_logs([new, old], self.archive), [self.archive / "S2" / "Power.log"])
        self.assertEqual((self.archive / "S2" / "Power.log").read_text(), "game two\nmore\n")
        self.assertEqual(save_logs([new, old], self.archive), [])
        old.unlink()  # the game deletes its oldest session
        self.assertEqual(all_logs([new], self.archive), [new, self.archive / "S1" / "Power.log"])

    def test_a_log_deleted_after_listing_is_read_from_its_saved_copy(self):
        """Catches: the owner's "No such file" error — the game deleted a session the
        replay tab had already listed, and the tab or viewer kept the dead path."""
        game_file = self.log("S1", "game one\n", 1000)
        save_logs([game_file], self.archive)
        self.assertEqual(still_there(game_file, self.archive), game_file)
        game_file.unlink()
        self.assertEqual(still_there(game_file, self.archive), self.archive / "S1" / "Power.log")
        gone = self.log("S9", "never saved\n", 1000)
        gone.unlink()
        with self.assertRaisesRegex(DataError, "no saved copy"):
            still_there(gone, self.archive)

    def test_logs_start_undecided_and_only_marked_copies_are_deleted(self):
        """Catches: a log marked without the user, a 'get rid of' log copied
        again, a kept or undecided copy deleted, the game's own file touched,
        or the mark lost after deleting."""
        old = self.log("Old", "a", 1000)
        self.log("Kept", "b", 2000)
        self.log("New", "c", 3000)
        save_logs([old, self.game / "Kept" / "Power.log", self.game / "New" / "Power.log"], self.archive)
        self.assertEqual(load_decisions(self.archive), {})  # nothing marked on its own
        set_decision("Old", DROP, self.archive)
        set_decision("Kept", KEEP, self.archive)
        set_decision("New", KEEP, self.archive)
        set_decision("New", None, self.archive)  # back to undecided
        self.assertEqual(load_decisions(self.archive), {"Old": DROP, "Kept": KEEP})
        old.write_text("a and more")
        self.assertEqual(save_logs([old], self.archive), [])  # not copied again
        self.assertEqual(delete_dropped(self.archive), ["Old"])
        self.assertEqual(sorted(p.name for p in self.archive.iterdir() if p.is_dir()), ["Kept", "New"])
        self.assertTrue(old.is_file())  # the game's own log is left alone
        self.assertEqual(load_decisions(self.archive)["Old"], DROP)
        with self.assertRaises(DataError):
            set_decision("Old", "maybe", self.archive)
        (self.archive / "decisions.json").write_text("{broken")
        with self.assertRaises(DataError):
            load_decisions(self.archive)

    def test_a_copy_bigger_than_its_log_is_replaced(self):
        """Catches: a wrong copy kept forever (e.g. a session name reused)."""
        log = self.log("S1", "short\n", 1000)
        target = self.archive / "S1" / "Power.log"
        target.parent.mkdir(parents=True)
        target.write_text("something much longer\n")
        save_logs([log], self.archive)
        self.assertEqual(target.read_text(), "short\n")

    def test_unreadable_log_is_a_clear_error_and_saver_keeps_going(self):
        """Catches: a crash from a log that vanished mid-save, or a saver that
        stops working after one failed save."""
        missing = self.game / "S9" / "Power.log"
        with self.assertRaisesRegex(DataError, "S9"):
            save_logs([missing], self.archive)
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise DataError("locked")
        saver = LogSaver(flaky, threaded=False)
        saver.save()
        self.assertEqual(saver.problem, "locked")
        saver.save()
        self.assertEqual((len(calls), saver.problem), (2, ""))


if __name__ == "__main__":
    unittest.main()


class DataFolderTests(unittest.TestCase):
    def test_named_data_folder_is_used_and_missing_file_falls_back(self):
        from unittest import mock
        from autobattle import data_folder as log_archive
        with tempfile.TemporaryDirectory() as folder:
            named = Path(folder) / "mine"
            file = Path(folder) / "data_folder.local.txt"
            with mock.patch.object(log_archive, "DATA_FOLDER_FILE", file):
                self.assertNotEqual(log_archive.default_data_folder(), named)   # no file: OS folder
                file.write_text(str(named) + "\n")
                self.assertEqual(log_archive.default_data_folder(), named)
