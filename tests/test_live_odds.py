"""Odds per combat while the game is written: a made-up log fed in pieces, the
board that keeps the lines, the rough-card hint and the background worker."""

import json
import random
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace
from pathlib import Path

from autobattle.card_file import load_cards
from autobattle.game_story import StoryReader
from autobattle.gui.odds_worker import OddsWorker
from autobattle.live import LogFollower
from autobattle.live_odds import OddsBoard, OddsEntry, format_line, rough_cards, simulate_entry
from tests.test_game_story import story_log

CARDS = [{"id": "FAKE_1", "name": "Pebble", "type": "MINION", "techLevel": 1, "attack": 3, "health": 4},
         {"id": "FAKE_9", "name": "Thorn", "type": "MINION", "techLevel": 1, "attack": 2, "health": 2},
         {"id": "FAKE_R", "name": "Rustle", "type": "MINION", "techLevel": 1, "attack": 1, "health": 1,
          "text": "<b>Deathrattle:</b> Summon a 1/1."}]
STAGES = (10, 20)


def cut_points():
    """Line counts at which the made-up game's first combat has just started, its result is
    in, and the second combat has just started."""
    lines = story_log()
    attacks = [i for i, line in enumerate(lines) if "BlockType=ATTACK" in line]
    hero_attacks = [i for i in attacks if "FAKE_HERO" in lines[i]]
    second = next(i for i in attacks if i > hero_attacks[0] and "Thorn" in lines[i])
    return lines, attacks[0] + 1, hero_attacks[0] + 2, second + 1


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "cards.json").write_text(json.dumps(CARDS))
        self.cards = load_cards(self.folder / "cards.json")
        self.log = self.folder / "Power.log"
        self.log.write_text("")
        self.follower = LogFollower(self.log, StoryReader)
        self.jobs = []
        self.board = OddsBoard(self.cards, {}, self.run_job)

    def run_job(self, entry, combat, names):
        """Stands in for the worker thread: works the combat out at once."""
        self.jobs.append(entry)
        simulate_entry(entry, combat, self.cards, {}, names, STAGES, seed=1)

    def combat(self):
        lines, start, *_ = cut_points()
        self.write(lines[:start])
        return self.follower.reader.combats[0]

    def write(self, lines):
        with open(self.log, "a") as log:
            log.write("".join(line + "\n" for line in lines))
        self.board.update(self.follower.poll(), self.follower.reader, self.follower.behind)


class PiecesTests(Case):
    def test_odds_appear_when_the_combat_starts_and_the_real_result_joins_them_later(self):
        # Catches: odds late (only after the fight), a result attached to the wrong
        # combat, odds shown as a verdict, older combats lost from the list.
        lines, first_start, first_end, second_start = cut_points()
        self.write(lines[:first_start - 1])
        self.assertEqual(self.board.lines(), [])          # boards not both built yet: nothing
        self.write(lines[first_start - 1:first_start])
        (line,) = self.board.lines()
        self.assertTrue(line.startswith("vs Rival Fake: win 100% · tie 0% · loss 0%"), line)
        self.assertIn("30 runs", line)
        self.assertNotIn("real", line)
        self.write(lines[first_start:first_end])
        # The made-up log says 5 damage; the simulator's only outcome is 3: flagged, not judged.
        self.assertTrue(self.board.lines()[0].endswith("real: won, 5 damage: NOT SEEN in 30 runs"))
        self.write(lines[first_end:second_start])
        newest, older = self.board.lines()
        self.assertTrue(newest.startswith("vs Rival Fake: win") and "real" not in newest, newest)
        self.assertIn("real: won", older)
        self.assertEqual(len(self.jobs), 2)
        self.write(lines[second_start:])
        self.assertIn("real: lost, 7 damage", self.board.lines()[0])
        for words in ("chance", "likely", "expected"):
            self.assertNotIn(words, " ".join(self.board.lines()))

    def test_each_result_goes_to_its_own_fight(self):
        # Catches: a result matched by turn number (or game alone) instead of the combat's own
        # number: here the turns are out of step with the combat numbers.
        from types import SimpleNamespace as NS
        turns = [NS(number=1, combat_number=2, result="lost", damage=7),
                 NS(number=2, combat_number=1, result="won", damage=3),
                 NS(number=3, combat_number=3, result="", damage=0)]
        reader = NS(stories=[NS(number=1, turns=turns)])
        self.board.entries = [OddsEntry(1, 1), OddsEntry(1, 2), OddsEntry(1, 3), OddsEntry(2, 1)]
        self.board.update([], reader)
        self.assertEqual([(e.result, e.damage) for e in self.board.entries],
                         [("won", 3), ("lost", 7), ("", 0), ("", 0)])

    def test_a_possible_result_says_possible(self):
        # Catches: "possible" never shown, or shown for a result the runs never had.
        entry = OddsEntry(1, 1, "H", result="won", damage=3)
        simulate_entry(entry, self.combat(), self.cards, {}, {}, STAGES, seed=1)
        self.assertTrue(format_line(entry).endswith("real: won, 3 damage: possible"))
        entry.result, entry.damage = "tie", 0
        self.assertIn("real: tie: NOT SEEN in 30 runs", format_line(entry))

    def test_an_old_log_read_at_once_gets_odds_for_its_last_combat_only(self):
        # Catches: fighting every old combat when a log is opened mid-game.
        lines = story_log()
        self.write(lines)
        self.assertEqual(len(self.jobs), 1)
        self.assertEqual(self.jobs[0].number, 2)

    def test_nothing_starts_while_the_log_is_still_being_caught_up(self):
        # Catches: odds worked out from a half-read log; the held combat must start once caught up.
        lines = story_log()
        self.log.write_text("".join(line + "\n" for line in lines))
        self.board.update(self.follower.poll(max_bytes=len(self.log.read_bytes()) - 1),
                          self.follower.reader, 5)
        self.assertEqual(self.jobs, [])
        self.board.update([], self.follower.reader, 0)
        self.assertEqual(len(self.jobs), 1)

    def test_only_the_last_few_combats_are_kept(self):
        # Catches: a list that grows for the whole game.
        board = OddsBoard(self.cards, {}, lambda *a: None, keep=2)
        combat = self.combat()
        for number in (1, 2, 3):
            combat.number = number
            board.update([combat], self.follower.reader)
        self.assertEqual([e.number for e in board.entries], [2, 3])

    def test_the_last_fight_is_the_newest_one_shown(self):
        # Catches: the overlay's "Best order" opening an older fight, or failing before any fight.
        board = OddsBoard(self.cards, {}, lambda *a: None)
        self.assertIsNone(board.last_fight())
        combat = self.combat()
        for number in (1, 2):
            combat.number = number
            board.update([combat], self.follower.reader)
        self.assertEqual(board.last_fight(), (combat.game, 2, combat.time))
        self.assertTrue(combat.time)

    def test_unknown_cards_say_so_instead_of_odds(self):
        # Catches: a crash, or numbers made up, for a board that cannot be built.
        board = OddsBoard({}, {}, lambda e, c, n: simulate_entry(e, c, {}, {}, n, STAGES))
        lines, start, *_ = cut_points()
        self.log.write_text("".join(line + "\n" for line in lines[:start]))
        board.update(self.follower.poll(), self.follower.reader)
        self.assertIn("not simulated", board.lines()[0])


class CompactTextTests(Case):
    def test_only_the_overall_odds_of_the_newest_fight(self):
        # Catches: extra text in the default view, the wrong fight, or Duos showing solo numbers.
        from autobattle.duos import DuosStats
        from autobattle.simulate import Stats
        from autobattle.live_odds import compact_text
        self.assertEqual(compact_text([]), "waiting for fight…")
        old = OddsEntry(1, 1, "A", stats=Stats(runs=10, wins_a=10))
        new = OddsEntry(1, 2, "B", stats=Stats(runs=100, wins_a=62, ties=8, wins_b=30), rough=["X (approx)"],
                        result="won", damage=3)
        self.assertEqual(compact_text([old, new]), "Win 62.00% · Tie 8.00% · Loss 30.00%")
        team = DuosStats(runs=10, wins_a=5, ties=1, wins_b=4)
        self.assertEqual(compact_text([OddsEntry(1, 3, "C", stats=team, duos=True)]), "Win 50.00% · Tie 10.00% · Loss 40.00%")
        self.assertEqual(compact_text([OddsEntry(1, 4, "D")]), "working out the odds…")
        self.assertEqual(compact_text([OddsEntry(1, 5, "E", note="not simulated (x)")]), "not simulated (x)")

    def test_the_kept_room_covers_every_line_in_any_font(self):
        # Catches: the overlay changing width while a fight's numbers are updated: a character wider than the ones
        # measured (a digit, "<"), a Duos stage or the error mark left out, or more battles giving "<0.01%".
        from autobattle import live_odds
        from autobattle.duos import DuosStats
        from autobattle.simulate import Stats
        rng = random.Random(1)
        for stages in (live_odds.STAGES, (200, 800, 49000)):
            runs = sum(stages)
            shares = [(0, 0), (1, 0), (1, 1), (runs - 1, 1), (runs - 2, 1), (runs, 0), (runs // 3, runs // 3)]
            shares += [(wins, rng.randint(0, runs - wins)) for wins in (rng.randint(0, runs) for _ in range(60))]
            with mock.patch.object(live_odds, "STAGES", stages):
                for number in range(20):   # made-up fonts: every character its own width; in half, digits alike
                    wide = dict.fromkeys("0123456789", 7) if number % 2 else {}
                    width = lambda text: sum(wide.setdefault(c, rng.randint(3, 12)) for c in text)
                    digit = max("0123456789", key=width)
                    for wins, ties in shares:
                        for kind, stage, errors in ((Stats, "", 0), (Stats, "", 7), (DuosStats, "", 0),
                                                    (DuosStats, "fight start", 12), (DuosStats, "board in", 0)):
                            stats = kind(runs=runs, wins_a=wins, ties=ties, wins_b=runs - wins - ties, errors=errors)
                            entries = [OddsEntry(1, 1, "A", stats=stats, duos=kind is DuosStats, refined=stage)]
                            line = live_odds.compact_text(entries)
                            room = max(map(width, live_odds.widest_compacts(entries, digit)))
                            self.assertLessEqual(width(line), room, line)

    def test_a_duos_game_with_unread_teams_says_so_and_runs_no_solo_odds(self):
        # Catches: solo odds shown as the odds in a Duos game whose teams were not read.
        from autobattle.live_odds import compact_text
        combat = self.combat()
        combat.teams_unread = True
        jobs = []
        board = OddsBoard(self.cards, {}, lambda *a: jobs.append(a))
        board.update([combat], SimpleNamespace(duos=[], card_names={}, stories=[]), 0)
        self.assertEqual(jobs, [])
        self.assertEqual(compact_text(board.entries), "Duos teams not read from the log")


class RoughTests(Case):
    def test_marks_status_and_catalog_gaps_but_not_handled_cards(self):
        # Catches: no warning for approx/partial cards or for cards with combat text and no
        # catalog entry; a warning for a card that is fine.
        card = self.combat()
        card.you.minions[0].card_id, card.opponent.minions[0].card_id = "FAKE_R", "FAKE_1"
        self.assertEqual(rough_cards(card, self.cards, {}, {}), ["Rustle (missing)"])
        self.assertEqual(rough_cards(card, self.cards, {"FAKE_R": {}}, {}), [])
        self.assertEqual(rough_cards(card, self.cards, {"FAKE_R": {}}, {"FAKE_1": "approx"}),
                         ["Pebble (approx)"])
        entry = OddsEntry(1, 1, "H", rough=["A (approx)", "B (partial)", "C (missing)"])
        simulate_entry(entry, card, self.cards, {}, {}, STAGES, seed=1)
        self.assertIn("rough: A (approx), B (partial) +1", format_line(entry))


class WorkerTests(Case):
    def test_newest_combat_wins_and_the_window_never_waits(self):
        # Catches: a thread that works the old combat to the end, or never finishes the new one.
        combat = self.combat()
        old, new = OddsEntry(1, 1), OddsEntry(1, 2)
        worker = OddsWorker(self.cards, {}, stages=(50, 50), seed=1)
        self.addCleanup(worker.close)
        worker.submit(old, combat, {})
        worker.submit(new, combat, {})
        self.assertTrue(worker.wait_idle())
        self.assertEqual((new.state, new.stats.runs), ("done", 100))
        self.assertIn(old.state, ("done", "stopped", "waiting"))

    def test_a_second_look_waits_for_the_first_estimate_but_not_for_another_combat(self):
        # Catches: the second look cutting the first estimate short (200 runs left on screen), or a
        # finished-with combat / an older second look still being worked on.
        worker = OddsWorker({}, {})
        entry, other = OddsEntry(1, 1), OddsEntry(1, 2)
        worker._running = (entry, SimpleNamespace())                       # the first estimate is running
        worker._job = (entry, SimpleNamespace(stage="fight start"), {})
        self.assertFalse(worker._newer_or_closing())
        worker._job = (other, SimpleNamespace(), {})                       # a newer combat
        self.assertTrue(worker._newer_or_closing())
        worker._running = (entry, SimpleNamespace(stage="fight start"))    # a second look, then a newer one
        worker._job = (entry, SimpleNamespace(stage="board in"), {})
        self.assertTrue(worker._newer_or_closing())


if __name__ == "__main__":
    unittest.main()


class CardDataNoteTests(unittest.TestCase):
    def test_log_stat_lines_reach_the_app_once(self):
        """Catches: a card-data line (stats the log corrects) handed to the app again each combat, lost,
        or the app's problems list taking a line twice. No window: the overlay only forwards these."""
        from autobattle.gui.app_shell import merge_problems, problems_note
        board = OddsBoard({}, {}, lambda *a: None)
        board.entries = [OddsEntry(1, 1, notes=["Card A: using the log"]),
                         OddsEntry(1, 2, notes=["Card A: using the log", "Card B: using the log"])]
        self.assertEqual(board.new_notes(), ["Card A: using the log", "Card B: using the log"])
        self.assertEqual(board.new_notes(), [])
        problems = ["Effect catalog, card X: bad."]
        self.assertEqual(merge_problems(problems, ["Card A: using the log"] * 2), ["Card A: using the log"])
        self.assertEqual(merge_problems(problems, ["Card A: using the log"]), [])
        self.assertEqual(problems_note(len(problems)), "2 card data problems (Help > Card data problems...)")


class ErrorMarkTests(unittest.TestCase):
    def test_battles_stopped_by_a_program_error_show_on_the_overlay_and_stay_out_of_the_odds(self):
        """Catches: errored battles counted as ties or in the shares, lost when the stages are added up,
        or not shown on the overlay's line and default view (solo and Duos)."""
        from autobattle.duos import DuosResult, DuosStats
        from autobattle.live_odds import _add, compact_text
        from autobattle.simulate import Stats
        part = Stats(runs=4, wins_a=3)
        part.add_error("RuntimeError: x")
        total = Stats()
        _add(total, part)
        self.assertEqual((total.runs, total.errors, total.first_error), (4, 1, "RuntimeError: x"))
        self.assertEqual(total.percent(total.wins_a), 100.0)
        entry = OddsEntry(1, 1, stats=total)
        self.assertIn("1 program error · 4 runs", format_line(entry))
        self.assertIn("1 program error", compact_text([entry]))
        duos = DuosStats()
        duos.add(DuosResult("A", 3))
        duos.add(DuosResult(None, 0, error="RuntimeError: y"))
        both = DuosStats()
        both.merge(duos)
        self.assertEqual((both.runs, both.errors, both.ties, both.percent(both.wins_a)), (2, 1, 0, 100.0))
        self.assertIn("1 program error", format_line(OddsEntry(1, 2, stats=both, duos=True)))
