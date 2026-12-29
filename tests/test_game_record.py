"""Saved game records (game_record.py): made-up logs only."""

import errno
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from autobattle import game_stream, game_record as gr
from autobattle.export_game import export_game
from autobattle.game_story import StoryReader, read_stories
from autobattle.live_odds import OddsBoard, OddsEntry
from autobattle.models import DataError
from autobattle.replay_file import read_replay
from autobattle.simulate import Stats
from tests.test_duos import duos_log, fight_lines
from tests.test_game_story import story_log
from tests.test_import import P

OVER = f"{P}TAG_CHANGE Entity=GameEntity tag=STATE value=COMPLETE "
NEW_GAME = f"{P}CREATE_GAME"


def game_lines(over=True):
    return story_log() + ([OVER] if over else [])


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.games = self.folder / "games"
        self.log = self.folder / "Session1" / "Power.log"
        self.log.parent.mkdir()

    def write(self, lines):
        self.log.write_text("\n".join(lines) + "\n")
        return self.log

    def reader(self, lines):
        reader = StoryReader()
        for line in lines:
            reader.feed(line + "\n")
        return reader


class GameOverTests(Case):
    def test_game_over_line_marks_the_game_finished(self):
        """Catches: a finished game not noticed, or one marked finished early."""
        self.assertEqual(self.reader(game_lines(over=False)).finished, [])
        self.assertEqual(self.reader(game_lines()).finished, [1])


class RoundTripTests(Case):
    def test_a_record_gives_the_same_fights_and_story_as_its_log(self):
        """Catches: any field lost or changed between the log's readers and the record (boards, enchantments,
        counters, results, attacks, shop offers)."""
        log = self.write(game_lines())
        (saved,) = gr.convert_log(log, self.games)
        self.assertTrue(saved.complete)
        self.assertEqual(saved.path.name, "Session1_g1.json")
        from_log, from_record = read_replay(log), read_replay(saved.path)
        self.assertEqual(from_log.fights, from_record.fights)
        self.assertEqual(len(from_record.fights), 2)
        with open(log) as lines:
            self.assertEqual(read_stories(lines), gr.read_stories(saved.path))
        # Every line of the game is kept beside it, names replaced.
        record = gr.load_record(saved.path)
        kept = game_stream.read_stream(self.games / record["stream"]["file"])
        self.assertEqual(len(kept.splitlines()), len(game_lines()))
        self.assertEqual(record["stream"]["lines"], len(game_lines()))
        self.assertNotIn("Tester", kept)
        self.assertIn("PlayerName=Player1", kept)

    def test_a_field_only_a_newer_app_knows_is_skipped_and_a_missing_one_gets_its_default(self):
        """Catches: every saved game unreadable after an added field, read by either app."""
        (saved,) = gr.convert_log(self.write(game_lines()), self.games)
        record = gr.load_record(saved.path)
        for entry in record["combats"]:
            entry["field of the future"] = 1
            del entry["damage_cap"]
        fights = gr.record_fights(record)
        self.assertEqual([f.combat.damage_cap for f in fights], [None] * len(record["combats"]))

    def test_duos_fight_keeps_all_four_boards_and_the_fight_start_values(self):
        """Catches: the four Duos boards, their order or the refined fight-start stage dropped."""
        log = self.write(duos_log(after=fight_lines()).splitlines())
        (saved,) = gr.convert_log(log, self.games)
        self.assertEqual(gr.load_record(saved.path)["mode"], "duos")
        (fight,) = read_replay(saved.path).fights
        self.assertEqual(fight, read_replay(log).fights[0])
        self.assertEqual(fight.duos.stage, "board in")

    def test_record_holds_no_player_name_and_refuses_a_battletag(self):
        """Catches: a player name leaking into a card name or hero name; a BattleTag saved."""
        reader = self.reader(game_lines())
        reader.player_names.add("Secretname#1234")
        reader.card_names["FAKE_1"] = "Secretname"
        record = gr.build_record(reader, 1)
        self.assertNotIn("Secretname", json.dumps(record))
        with self.assertRaises(DataError):
            gr.build_record(reader, 1, session="Foo#1234")

    def test_lobby_types_come_from_the_shops_and_players_are_labels(self):
        """Catches: lobby types not read from the shops' single-type minions."""
        info = lambda races: type("Info", (), {"races": races})
        cards = {"FAKE_1": info(["BEAST"]), "FAKE_2": info(["DEMON", "PIRATE"]), "FAKE_3": info(["ALL"])}
        record = gr.build_record(self.reader(game_lines()), 1, "S", cards)
        self.assertEqual(record["lobby_types"], ["BEAST"])
        self.assertEqual(record["players"][0]["label"], "You")


class SaveTests(Case):
    def record(self, over=True):
        return gr.build_record(self.reader(game_lines(over)), 1, "S1")

    def test_a_finished_record_is_never_replaced_by_less(self):
        """Catches: an incomplete or smaller record overwriting a complete one; the shown odds lost."""
        full = self.record()
        full["combats"][0]["shown_odds"] = {"first": {"runs": 3, "win": 100.0, "tie": 0.0, "loss": 0.0, "duos": False}}
        path = gr.save_record(full, self.games)
        before = path.read_bytes()
        self.assertIsNone(gr.save_record(self.record(over=False), self.games))
        self.assertEqual(path.read_bytes(), before)

    def test_shown_odds_of_the_older_record_are_carried_into_a_fuller_one(self):
        """Catches: odds saved by an older version (one decimal) being dropped or changed on reading."""
        early = self.record(over=False)
        early["combats"][0]["shown_odds"] = {"first": {"runs": 1000, "win": 62.4, "tie": 0.1, "loss": 37.5, "duos": False}}
        path = gr.save_record(early, self.games)
        gr.save_record(self.record(), self.games)   # finished, converted from the log: no odds of its own
        saved = gr.load_record(path)
        self.assertTrue(saved["complete"])
        self.assertEqual(saved["combats"][0]["shown_odds"], early["combats"][0]["shown_odds"])

    def test_an_incomplete_record_is_replaced_by_the_finished_one(self):
        incomplete = gr.save_record(self.record(over=False), self.games)
        self.assertFalse(gr.load_record(incomplete)["complete"])
        gr.save_record(self.record(), self.games)
        self.assertTrue(gr.load_record(incomplete)["complete"])
        self.assertEqual([p.name for p in self.games.iterdir()], ["S1_g1.json"])   # no temp file left

    def test_unreadable_old_file_is_moved_aside_and_a_newer_one_is_left(self):
        """Catches: data lost by overwriting a file this version can't read."""
        target = self.games / "S1_g1.json"
        self.games.mkdir()
        target.write_text("{not json")
        gr.save_record(self.record(), self.games)
        self.assertTrue((self.games / "S1_g1.bad").is_file())
        newer = json.loads(target.read_text())
        newer["version"] = 99
        target.write_text(json.dumps(newer))
        self.assertIsNone(gr.save_record(self.record(), self.games))
        self.assertEqual(json.loads(target.read_text())["version"], 99)
        with self.assertRaises(DataError):
            gr.load_record(target)

    def test_a_version_1_record_loads_and_is_upgraded_keeping_a_checked_copy(self):
        """Catches: an older record refused or set aside, its turns not given the new fields' defaults,
        the upgrade dropping what only the old one held, or no copy of it kept before it is replaced."""
        old = self.record()
        old["version"] = 1
        old["lobby_types"] = ["BEAST"]
        for turn in old["turns"]:
            for key in ("lobby", "opponent_player", "refresh_log"):
                del turn[key]
        self.games.mkdir()
        target = self.games / "S1_g1.json"
        target.write_text(json.dumps(old))
        before = target.read_bytes()
        story = gr.record_story(gr.load_record(target))
        self.assertEqual((story.turns[0].lobby, story.turns[0].opponent_player, story.turns[0].refresh_log),
                         ([], 0, []))
        self.assertEqual(gr.save_record(self.record(), self.games), target)
        upgraded = gr.load_record(target)
        self.assertEqual((upgraded["version"], upgraded["lobby_types"]), (gr.VERSION, ["BEAST"]))
        self.assertTrue(upgraded["turns"][0]["lobby"])
        self.assertEqual((self.games / "S1_g1.v1").read_bytes(), before)
        self.assertFalse((self.games / "S1_g1.bad").exists())

    def test_an_upgrade_that_would_change_a_stored_value_keeps_the_old_record(self):
        """Catches: an upgrade switching to a record that lost or changed a value the older one held
        (stored data is never lost in a conversion)."""
        old = self.record()
        old["version"] = 2
        old["turns"][0]["bought"] = [["Something else", "FAKE_OTHER"]]
        self.games.mkdir()
        target = self.games / "S1_g1.json"
        target.write_text(json.dumps(old))
        before = target.read_bytes()
        self.assertIsNone(gr.save_record(self.record(), self.games))
        self.assertEqual(target.read_bytes(), before)
        beside = json.loads((self.games / "S1_g1.v3-differs").read_text())
        self.assertEqual(beside["version"], gr.VERSION)
        self.assertEqual(gr.differences(old, beside), ["turns[0].bought[0][0]", "turns[0].bought[0][1]"])

    def test_a_file_of_another_game_is_not_overwritten(self):
        other = self.record()
        other["game"] = 1
        path = gr.save_record(other, self.games)
        data = json.loads(path.read_text())
        data["session"] = "elsewhere"
        path.write_text(json.dumps(data))
        with self.assertRaises(DataError):
            gr.save_record(self.record(), self.games)


class Interrupted(BaseException):
    """The program stopping at that point (not an error the code may catch)."""


class UpgradeSafetyTests(Case):
    """The v2 -> v3 upgrade of a saved record (code-standards "Converting stored data never loses any")."""

    def setUp(self):
        super().setUp()
        self.new = gr.build_record(self.reader(game_lines()), 1, "S1")
        old = json.loads(json.dumps(self.new))
        old["version"] = 2
        for turn in old["turns"]:
            for key in ("events", "start", "end"):
                del turn[key]
        self.games.mkdir()
        self.target = self.games / "S1_g1.json"
        self.target.write_text(json.dumps(old))
        self.before = self.target.read_bytes()

    def fresh(self):
        return json.loads(json.dumps(self.new))

    def files(self):
        return {p.name: p.read_bytes() for p in self.games.iterdir()}

    def assert_old_kept(self):
        self.assertEqual(self.target.read_bytes(), self.before)
        self.assertEqual(gr.load_record(self.target)["version"], 2)

    def assert_upgraded_once(self):
        self.assertEqual(gr.load_record(self.target)["version"], gr.VERSION)
        copies = {n: b for n, b in self.files().items() if n.startswith("S1_g1.v2")}
        self.assertEqual(copies, {"S1_g1.v2": self.before})
        self.assertFalse([n for n in self.files() if n.endswith((".lock", gr.DIFFERS))])

    def test_an_interruption_at_any_step_leaves_the_old_record_and_the_next_try_finishes(self):
        """Catches: a stop between making the copy and switching (or mid-write) leaving no usable record,
        a half-written copy taken for a whole one, or the next try making a second copy."""
        real_write, real_replace = gr._write_temp, os.replace
        steps = []

        def count(kind, real):
            def step(*args):
                steps.append(kind)
                return real(*args)
            return step

        with mock.patch.object(gr, "_write_temp", count("write", real_write)), \
                mock.patch.object(gr.os, "replace", count("replace", real_replace)):
            gr.save_record(self.fresh(), self.games)
        self.assertEqual(steps, ["write", "replace", "write", "replace"])   # copy, then the new record
        for stop in range(len(steps)):
            for after in (False, True):
                with self.subTest(stop=stop, after=after):
                    for path in self.games.iterdir():
                        path.unlink()
                    self.target.write_bytes(self.before)
                    calls = []

                    def cut(real):
                        def step(*args):
                            calls.append(1)
                            if len(calls) - 1 == stop and not after:
                                raise Interrupted
                            result = real(*args)
                            if len(calls) - 1 == stop:
                                raise Interrupted
                            return result
                        return step

                    with mock.patch.object(gr, "_write_temp", cut(real_write)), \
                            mock.patch.object(gr.os, "replace", cut(real_replace)), self.assertRaises(Interrupted):
                        gr.save_record(self.fresh(), self.games)
                    if stop < len(steps) - 1 or not after:
                        self.assert_old_kept()
                    gr.save_record(self.fresh(), self.games)
                    self.assert_upgraded_once()

    def test_a_copy_that_is_not_whole_stops_the_upgrade(self):
        """Catches: switching to the new record after a damaged copy of the old one (or a damaged new file)."""
        real = gr._write_temp
        for bad in (1, 2):   # 1: the copy of the old record, 2: the new record
            with self.subTest(bad=bad):
                calls = []

                def damaged(temp, data):
                    calls.append(1)
                    real(temp, data[:-5] if len(calls) == bad else data)

                with mock.patch.object(gr, "_write_temp", damaged), self.assertRaises(DataError) as said:
                    gr.save_record(self.fresh(), self.games)
                self.assertIn("kept as it was", str(said.exception))
                self.assert_old_kept()
                self.assertFalse([n for n in self.files() if n.endswith((".tmp", ".lock"))])
                if bad == 1:
                    self.assertFalse((self.games / "S1_g1.v2").exists())

    def test_a_full_disk_leaves_the_old_record_and_says_so(self):
        """Catches: a full disk losing the old record, or a raw error instead of a plain message."""
        for full in (1, 2):
            with self.subTest(full=full):
                calls, real = [], gr._write_temp

                def write(temp, data):
                    calls.append(1)
                    if len(calls) == full:
                        raise OSError(errno.ENOSPC, "No space left on device")
                    real(temp, data)

                with mock.patch.object(gr, "_write_temp", write), self.assertRaises(DataError) as said:
                    gr.save_record(self.fresh(), self.games)
                self.assertIn("kept as it was", str(said.exception))
                self.assert_old_kept()

    def test_an_older_copy_that_differs_is_never_overwritten(self):
        """Catches: the old record's copy written over an earlier, different copy of that name (data lost)."""
        earlier = self.games / "S1_g1.v2"
        earlier.write_bytes(b"an earlier copy with other contents")
        gr.save_record(self.fresh(), self.games)
        self.assertEqual(earlier.read_bytes(), b"an earlier copy with other contents")
        self.assertEqual((self.games / "S1_g1.v2-2").read_bytes(), self.before)
        self.assertEqual(gr.load_record(self.target)["version"], gr.VERSION)

    def test_opening_the_upgraded_record_again_changes_nothing(self):
        """Catches: a second open upgrading again, making another copy, or rewriting the file."""
        gr.save_record(self.fresh(), self.games)
        after = self.files()
        self.assertIsNone(gr.save_record(self.fresh(), self.games))
        self.assertEqual(self.files(), after)
        self.assert_upgraded_once()

    def test_two_copies_of_the_app_at_once_upgrade_it_once(self):
        """Catches: two programs upgrading one record together (two copies, a copy of the new record kept as
        the old one, or one writing over the other); a save given up because the other was just deleting its
        lock (Windows refuses the name for that moment), or tried so long where the folder can't be written that the
        overlay freezes (it saves on the window's thread), also with a closed program's lock left there."""
        start = threading.Barrier(2)
        errors, real, refusals = [], os.open, [2]

        def being_deleted(path, flags, *mode, **options):
            if str(path).endswith(".json.lock") and refusals[0] > 0:
                refusals[0] -= 1
                raise PermissionError(13, "being deleted")
            return real(path, flags, *mode, **options)

        def save():
            start.wait()
            try:
                gr.save_record(self.fresh(), self.games)
            except DataError as err:   # waiting too long for the other is allowed: it is tried again later
                errors.append(err)

        threads = [threading.Thread(target=save) for _ in range(2)]
        with mock.patch.object(gr.os, "open", being_deleted):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(errors, [])
            self.assert_upgraded_once()
            refusals[0] = 10 ** 6
            began = time.monotonic()
            with self.assertRaisesRegex(DataError, "being deleted"):
                gr.save_record(self.fresh(), self.games)
            self.assertLess(time.monotonic() - began, 1)
        lock = self.games / "S1_g1.json.lock"
        lock.touch()
        os.utime(lock, (time.time() - gr.LOCK_STALE - 5,) * 2)
        began = time.monotonic()
        with mock.patch.object(gr.compat, "replace_file", side_effect=PermissionError(13, "not allowed")), \
                self.assertRaisesRegex(DataError, "not allowed"):
            gr.save_record(self.fresh(), self.games)
        self.assertLess(time.monotonic() - began, 1)

    def test_a_record_held_or_changed_by_another_program_is_not_written_over(self):
        """Catches: a save ignoring another program's lock, never taking over a lock left by a closed one,
        or switching after another program changed the file."""
        lock = self.games / "S1_g1.json.lock"
        lock.touch()
        with mock.patch.object(gr, "LOCK_WAIT", 0.1), self.assertRaises(DataError):
            gr.save_record(self.fresh(), self.games)
        self.assert_old_kept()
        os.utime(lock, (time.time() - gr.LOCK_STALE - 5,) * 2)   # left by a program that stopped
        real = gr._write_temp

        def other_program_writes(temp, data):
            real(temp, data)
            if temp.name.startswith("S1_g1.json."):
                self.target.write_bytes(b"written by another program")

        with mock.patch.object(gr, "_write_temp", other_program_writes), self.assertRaises(DataError):
            gr.save_record(self.fresh(), self.games)
        self.assertEqual(self.target.read_bytes(), b"written by another program")
        self.assertFalse(lock.exists())

    def test_a_first_save_waits_for_the_lock_too(self):
        """Catches: the overlay and the sweep writing a new game's first record at once (the less complete
        one could land last)."""
        self.target.unlink()
        (self.games / "S1_g1.json.lock").write_bytes(b"another program")
        with mock.patch.object(gr, "LOCK_WAIT", 0.1), self.assertRaises(DataError):
            gr.save_record(self.fresh(), self.games)
        self.assertFalse(self.target.exists())

    def test_a_record_with_missing_parts_or_that_cannot_be_read_is_never_lost(self):
        """Catches: a damaged old record stopping the whole sweep with a raw error, or being written over."""
        damaged = json.loads(self.before)
        del damaged["combats"]
        self.target.write_text(json.dumps(damaged))
        kept = self.target.read_bytes()
        gr.save_record(self.fresh(), self.games)
        self.assertEqual((self.games / "S1_g1.bad").read_bytes(), kept)
        self.assertEqual(gr.load_record(self.target)["version"], gr.VERSION)
        self.target.write_bytes(self.before)
        real = Path.read_bytes

        def busy(path):
            if path == self.target:
                raise PermissionError(13, "held open by another program")
            return real(path)

        with mock.patch.object(Path, "read_bytes", busy), self.assertRaises(DataError):
            gr.save_record(self.fresh(), self.games)
        self.assert_old_kept()

    def test_a_reading_that_differs_is_kept_beside_and_said_in_plain_words(self):
        """Catches: a failed comparison never shown to the person (only printed where nobody looks)."""
        old = json.loads(self.before)
        old["turns"][0]["bought"] = [["Something else", "FAKE_OTHER"]]
        self.target.write_text(json.dumps(old))
        kept = self.target.read_bytes()
        self.assertIsNone(gr.save_record(self.fresh(), self.games))
        self.assertEqual(self.target.read_bytes(), kept)
        found = gr.not_upgraded(self.games)
        self.assertEqual([p.name for p in found], ["S1_g1.v3-differs"])
        text = gr.not_upgraded_text(found, self.games)
        self.assertIn("1 saved game was not upgraded", text)
        self.assertIn("kept unchanged", text)
        self.assertIn("S1_g1.v3-differs", text)


class RecorderTests(Case):
    def test_saves_at_game_over_then_an_unfinished_game_when_the_next_one_starts(self):
        """Catches: nothing saved at game over; a game that never ended lost; the log's close not saving the
        game in progress."""
        reader, recorder = StoryReader(), gr.GameRecorder("S1", self.games)
        lines = game_lines(over=False)
        for line in lines:
            reader.feed(line + "\n")
        self.assertEqual(recorder.update(reader), [])
        reader.feed(OVER + "\n")
        (saved,) = recorder.update(reader)
        self.assertTrue(saved.complete)
        self.assertEqual(recorder.update(reader), [])   # nothing more is due
        for line in lines[1:]:                          # game 2 starts and never ends
            reader.feed(line + "\n")
        self.assertEqual(recorder.update(reader), [])   # game 1 is already saved; game 2 is running
        (partial,) = recorder.update(reader, final=True)
        self.assertEqual((partial.game, partial.complete), (2, False))
        self.assertEqual(sorted(p.name for p in self.games.iterdir()), ["S1_g1.json", "S1_g2.json"])

    def test_a_game_that_never_finished_is_saved_when_the_next_starts(self):
        reader, recorder = StoryReader(), gr.GameRecorder("S1", self.games)
        for line in game_lines(over=False) + [NEW_GAME]:
            reader.feed(line + "\n")
        (saved,) = recorder.update(reader)
        self.assertEqual((saved.game, saved.complete), (1, False))


class OddsHistoryTests(unittest.TestCase):
    def test_the_board_keeps_each_estimate_after_it_leaves_the_screen(self):
        """Catches: shown estimates lost when only the last few combats are kept."""
        board = OddsBoard({}, {}, lambda *a: None, keep=1)
        for number, wins in ((1, 3), (2, 1)):
            entry = OddsEntry(1, number)
            entry.stats = Stats(runs=4, wins_a=wins, wins_b=4 - wins)
            board.entries = [entry]
            board._note_shown()
        self.assertEqual(board.history[(1, 1)]["first"], {"runs": 4, "win": 75.0, "tie": 0.0, "loss": 25.0, "duos": False})
        self.assertEqual(set(board.history), {(1, 1), (1, 2)})
        board.reset()
        self.assertEqual(board.history, {})


class UseTests(Case):
    def test_test_copy_of_a_record_is_the_record_and_a_json_file_reads_like_a_log(self):
        """Catches: a record not copied, a BattleTag-like record copied, a record in inbox/ not checked."""
        (saved,) = gr.convert_log(self.write(game_lines()), self.games)
        done = export_game(saved.path, self.folder / "exports")
        self.assertEqual(done.path.read_bytes(), saved.path.read_bytes())
        self.assertIn("record", done.describe())
        bad = self.folder / "bad.json"
        bad.write_text(saved.path.read_text().replace('"You"', '"Foo#1234"'))
        with self.assertRaises(DataError):
            export_game(bad, self.folder / "exports")

    def test_replay_tab_reads_a_record_as_one_game(self):
        """Catches: the replay tab's reader (no window needed) failing on a saved record."""
        from autobattle.gui.replay_tab import _read_file
        (saved,) = gr.convert_log(self.write(game_lines()), self.games)
        stories, problem = _read_file(saved.path)
        self.assertIsNone(problem)
        self.assertEqual([s.number for s in stories], [1])
        self.assertEqual(len(stories[0].turns), 2)

    def test_command_line_saves_records_of_a_log(self):
        import contextlib
        import io
        log = self.write(game_lines())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = gr.main([str(log)], logs=[log], folder=self.games, cards={})
        self.assertEqual(code, 0)
        self.assertIn("game 1 (complete): saved Session1_g1.json", out.getvalue())


if __name__ == "__main__":
    unittest.main()
