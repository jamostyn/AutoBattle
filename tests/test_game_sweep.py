"""Every game saved on its own (game_sweep.py): made-up logs and folders only."""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from autobattle import game_record as gr
from autobattle import game_sweep
from autobattle.log_archive import DROP, set_decision
from autobattle.models import DataError
from tests.test_game_record import OVER, game_lines


class SweepTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.game, self.archive, self.games = root / "Logs", root / "data" / "logs", root / "data" / "games"

    def log(self, session, lines, age=3600):
        path = self.game / session / "Power.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n")
        when = 1_000_000 - age
        os.utime(path, (when, when))
        return path

    def sweep(self, logs, **kw):
        return game_sweep.record_all(logs, self.archive, self.games, cards={}, now=lambda: 1_000_000, **kw)

    def names(self):
        return sorted(p.name for p in self.games.glob("*.json"))

    def test_games_of_logs_nobody_followed_are_saved_and_not_read_again(self):
        """Catches: last night's games lost because the overlay was closed; a log read over and over."""
        a, b = self.log("S1", game_lines()), self.log("S2", game_lines())
        self.assertEqual(len(self.sweep([a, b])), 2)
        self.assertEqual(self.names(), ["S1_g1.json", "S2_g1.json"])
        self.assertEqual(self.sweep([a, b]), [])   # unchanged: nothing read

    def test_a_log_read_into_an_older_record_version_is_read_again_once(self):
        """Catches: old games never upgraded unless someone clicks (the sweep skipped a log of the same
        size), or an upgraded log read again every few minutes."""
        log = self.log("S1", game_lines())
        self.games.mkdir(parents=True)
        (self.games / game_sweep.STATE_NAME).write_text('{"S1": %d}' % log.stat().st_size)   # as earlier versions wrote it
        self.assertEqual(len(self.sweep([log])), 1)
        self.assertEqual(gr.load_record(self.games / "S1_g1.json")["version"], gr.VERSION)
        self.assertEqual(self.sweep([log]), [])

    def test_an_old_record_kept_because_the_new_reading_differs_is_said_at_every_sweep(self):
        """Catches: a failed upgrade comparison never reaching the person (the app shows the sweep's problem)."""
        log = self.log("S1", game_lines())
        self.sweep([log])
        target = self.games / "S1_g1.json"
        old = gr.load_record(target)
        old["version"] = 2
        old["turns"][0]["bought"] = [["Something else", "FAKE_OTHER"]]
        target.write_text(json.dumps(old))
        kept = target.read_bytes()
        (self.games / game_sweep.STATE_NAME).unlink()
        for _ in range(2):   # the log is read once; the sentence stays while the new reading is beside it
            with self.assertRaises(DataError) as said:
                self.sweep([log])
            self.assertIn("1 saved game was not upgraded", str(said.exception))
            self.assertIn("S1_g1.v3-differs", str(said.exception))
        self.assertEqual(target.read_bytes(), kept)

    def test_a_log_that_grew_is_read_again_and_the_unfinished_game_becomes_complete(self):
        """Catches: a game saved as unfinished and never completed once its end line was written."""
        log = self.log("S1", game_lines(over=False))
        (first,) = self.sweep([log])
        self.assertFalse(first.complete)
        with open(log, "a") as f:
            f.write(OVER + "\n")
        os.utime(log, (1_000_000 - 3000,) * 2)
        (second,) = self.sweep([log])
        self.assertTrue(second.complete)
        self.assertTrue(gr.load_record(self.games / "S1_g1.json")["complete"])

    def test_a_log_still_being_written_is_left_to_the_overlay(self):
        """Catches: a running game's big log re-read every few minutes."""
        log = self.log("S1", game_lines(), age=5)
        self.assertEqual(self.sweep([log]), [])
        self.assertEqual(self.names(), [])
        os.utime(log, (1_000_000 - 3600,) * 2)
        self.assertEqual(len(self.sweep([log])), 1)

    def test_a_log_marked_get_rid_of_is_skipped_and_a_bad_log_stops_nothing(self):
        """Catches: a dropped session coming back as records; one unreadable log keeping the others unsaved."""
        dropped, good, bad = self.log("S1", game_lines()), self.log("S2", game_lines()), self.log("S3", game_lines())
        set_decision("S1", DROP, self.archive)
        bad.chmod(0)
        try:
            if os.access(bad, os.R_OK):
                self.skipTest("this account can read a file with no permissions")
            with self.assertRaises(DataError):
                self.sweep([dropped, good, bad])
        finally:
            bad.chmod(0o644)
        self.assertEqual(self.names(), ["S2_g1.json"])
        self.assertEqual(len(self.sweep([dropped, good, bad])), 1)   # S3 was not marked read: tried again

    def test_each_writer_of_a_game_has_its_own_temp_file(self):
        """Catches: the overlay and the sweep saving one game at once through the same temp file."""
        seen, real = [], os.replace
        os.replace = lambda source, target: (seen.append(Path(source).name), real(source, target))[1]
        try:
            gr.save_record(gr.build_record(self._reader(), 1, "S1"), self.games)
        finally:
            os.replace = real
        self.assertEqual(len(seen), 1)
        self.assertIn(str(threading.get_ident()), seen[0])
        self.assertEqual(list(self.games.glob("*.tmp")), [])

    def _reader(self):
        reader = gr.StoryReader()
        for line in game_lines():
            reader.feed(line + "\n")
        return reader


if __name__ == "__main__":
    unittest.main()
