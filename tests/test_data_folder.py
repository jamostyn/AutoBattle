"""The one data folder: its order, the saved choice, and the copy-over, all in temp folders."""

import tempfile
import unittest
from pathlib import Path

from autobattle import data_folder as df
from autobattle.models import DataError


class DataFolderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.pointer = self.root / "os" / "data_folder.json"
        self.local = self.root / "data_folder.local.txt"
        self.os_folder = self.root / "os"

    def resolve(self, env=""):
        return df.resolve(env=env, local_file=self.local, pointer=self.pointer, os_folder=self.os_folder)

    def test_order_env_then_local_file_then_saved_choice_then_os_folder(self):
        """Catches: any layer winning over one above it, or a missing or empty file breaking the next."""
        self.assertEqual(self.resolve(), (self.os_folder, "OS default"))
        df.save_choice(self.root / "chosen", self.pointer)
        self.assertEqual(self.resolve(), (self.root / "chosen", "saved choice"))
        self.local.write_text("  \n")                    # empty file: ignored
        self.assertEqual(self.resolve()[1], "saved choice")
        self.local.write_text(f"{self.root / 'local'}\n")
        self.assertEqual(self.resolve(), (self.root / "local", "local file"))
        self.assertEqual(self.resolve(env=str(self.root / "e" / "logs")), (self.root / "e", "env"))

    def test_a_broken_saved_file_means_the_os_folder(self):
        """Catches: a crash at start-up on a damaged setting file."""
        self.pointer.parent.mkdir(parents=True)
        self.pointer.write_text("{not json")
        self.assertEqual(self.resolve()[1], "OS default")
        self.pointer.write_text('{"data_folder": 5}')
        self.assertEqual(self.resolve()[1], "OS default")

    def test_the_saved_choice_makes_the_folder_and_reports_a_failure(self):
        """Catches: a choice that is lost, or a failed save that passes silently."""
        df.save_choice(self.root / "a" / "b", self.pointer)
        self.assertTrue((self.root / "a" / "b").is_dir())
        (self.root / "file").write_text("x")
        with self.assertRaises(DataError):
            df.save_choice(self.root / "file" / "sub", self.pointer)

    def test_copy_over_never_overwrites_and_can_repeat(self):
        """Catches: overwriting a file the new folder has, moving or deleting an old one,
        missing the nested logs and records, or a second run copying again."""
        old, new = self.root / "old", self.root / "new"
        for rel, text in [("logs/S1/Power.log", "old1"), ("logs/decisions.json", "{}"), ("games/S1_g1.json", "rec"),
                          ("exports/x.log", "not copied"), ("app-state/settings.json", "not copied")]:
            (old / rel).parent.mkdir(parents=True, exist_ok=True)
            (old / rel).write_text(text)
        (new / "logs" / "S1").mkdir(parents=True)
        (new / "logs" / "S1" / "Power.log").write_text("new1")   # the new one is kept
        self.assertEqual(df.copy_over(old, new), 2)
        self.assertEqual((new / "logs" / "S1" / "Power.log").read_text(), "new1")
        self.assertEqual((new / "games" / "S1_g1.json").read_text(), "rec")
        self.assertFalse((new / "exports").exists())
        self.assertEqual((old / "logs" / "S1" / "Power.log").read_text(), "old1")
        self.assertEqual(df.copy_over(old, new), 0)

    def test_nothing_to_copy_from_the_same_or_a_missing_folder(self):
        """Catches: copying a folder onto itself, or failing when the old folder does not exist."""
        self.assertEqual(df.missing_files(self.root / "nope", self.root / "new"), [])
        (self.root / "same" / "logs").mkdir(parents=True)
        (self.root / "same" / "logs" / "a").write_text("x")
        self.assertEqual(df.missing_files(self.root / "same", self.root / "same"), [])

    def test_the_offer_is_made_once_per_folder(self):
        """Catches: asking again for a folder already offered, or never asking for a different one."""
        old, new, other = self.root / "old", self.root / "new", self.root / "other"
        (old / "logs").mkdir(parents=True)
        (old / "logs" / "a").write_text("x")
        df.save_choice(new, self.pointer)
        self.assertEqual(len(df.offer_due(old, new, self.pointer)), 1)
        df.mark_offered(new, self.pointer)
        self.assertEqual(df.offer_due(old, new, self.pointer), [])
        df.save_choice(other, self.pointer)
        self.assertEqual(len(df.offer_due(old, other, self.pointer)), 1)
        df.save_choice(new, self.pointer)     # back to a folder offered before: the offer was forgotten
        self.assertEqual(len(df.offer_due(old, new, self.pointer)), 1)


if __name__ == "__main__":
    unittest.main()
