"""Battle replay: step capture, reading a replay file, building and running a fight,
the viewer's drawing helpers (no window) and the viewer itself (window, skipped here)."""

import json
import random
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from autobattle import vocabulary as V
from autobattle.battle_capture import ATTACKER, NEW, SHIELD, TARGET, arrow, record
from autobattle.card_file import load_cards
from autobattle.models import Slot, Warband
from autobattle.replay_file import read_replay
from autobattle.replay_fight import (ScratchLibrary, attack_steps, card_lines, frame_at, find_outcome, outcome_lines,
                                     play, setup_fight, simulate)
from tests.helpers import FakePrompts, hidden_root, mk, wait_until
from tests.test_game_story import story_log
from tests.test_inbox_check import CARDS

TEXT_CARDS = [{**CARDS[0], "text": "<b>Taunt</b>. Does [x]a thing"}, CARDS[1]]


def fake_file(folder):
    path = Path(folder) / "Power.log"
    lines = ["D 00:00:00.0000000 GameState.DebugPrintGame() - GameType=GT_BATTLEGROUNDS",
             *[l for l in story_log() if "DebugPrintGame" not in l]]
    path.write_text("\n".join(lines) + "\n")
    return path


class CaptureTests(unittest.TestCase):
    def setUp(self):
        egg = mk("Egg", 1, 1)
        self.minions = {m.name: m for m in [
            mk("Guard", 2, 3, keywords=[V.DIVINE_SHIELD]),
            mk("Popper", 1, 1, effects=[{"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Egg", "count": 1}]),
            mk("Striker", 4, 2), egg]}
        self.a = Warband("A", 1, [Slot("Guard"), Slot("Popper")])
        self.b = Warband("B", 1, [Slot("Striker"), Slot("Striker")])

    def test_roles_arrows_shield_and_new_minions(self):
        """Catches: no attacker/target marks, an arrow pointing at the wrong card, a shield pop
        or a summon not marked."""
        _, steps, _, _ = record(self.minions, self.a, self.b, 3)
        attacks = [s for s in steps if s.kind == "attack"]
        self.assertTrue(attacks)
        for step in attacks:
            (side_a, pos_a), (side_t, pos_t) = arrow(step)
            self.assertNotEqual(side_a, side_t)
            self.assertEqual(step.roles[step.boards[side_a][pos_a].ident], ATTACKER)
            self.assertEqual(step.roles[step.boards[side_t][pos_t].ident], TARGET)
        self.assertIsNone(arrow(next(s for s in steps if s.kind != "attack")))
        self.assertIn(SHIELD, {r for s in steps if s.kind == "shield" for r in s.roles.values()})
        summoned = [s for s in steps if s.kind == "summoned"]
        self.assertTrue(summoned)
        self.assertIn(NEW, summoned[0].roles.values())
        self.assertIn("dies", {s.kind for s in steps})

    def test_player_card_acting_during_setup(self):
        """Catches: the viewer crashing ("no attribute 'steps'") when a player card's
        "this game so far" bonus writes a line while the boards are still being set up."""
        from autobattle.combat import Battle
        from autobattle.models import PlayerCard
        bonus = PlayerCard("Blessing", "player_enchantment", [{
            "trigger": V.GAME_SO_FAR, "action": V.GAME_BUFF, "group": "Beast",
            "attack": 0, "health": 0, "counters": {"attack": 1, "health": 2}, "pool_only": True}])
        pal = mk("Pal", 3, 3, types=["Beast"])
        minions = {**self.minions, "Pal": pal}
        a = Warband("A", 1, [Slot("Pal")], extras=[{"card": "", "name": "Blessing", "kind": bonus.kind,
                                                   "values": [4, 7], "player_card": "Blessing"}])
        plain = Battle(minions, a, self.b, rng=random.Random(1), keep_log=True,
                       player_cards={"Blessing": bonus})
        self.assertTrue(plain.log, "the setup must write a line, or this test checks nothing")
        _, steps, _, _ = record(minions, a, self.b, 1, player_cards={"Blessing": bonus})
        self.assertTrue(steps)

    def test_frames_run_from_start_to_result(self):
        """Catches: positions outside the recording, a missing start or result frame."""
        recording = record(self.minions, self.a, self.b, 3)
        last = len(recording[1]) + 1
        self.assertEqual(frame_at(recording, -5).number, 0)
        self.assertEqual(frame_at(recording, 0).text, "Start of the fight")
        self.assertEqual(frame_at(recording, 99).number, last)
        self.assertRegex(frame_at(recording, last).text, "wins and deals|Tie")
        self.assertEqual(len(attack_steps(recording)), sum(s.kind == "attack" for s in recording[1]))


class ReplayFightTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = fake_file(self.folder)
        card_file = self.folder / "cards.json"
        card_file.write_text(json.dumps(TEXT_CARDS))
        self.cards = load_cards(card_file)

    def test_fights_are_paired_with_what_really_happened(self):
        """Catches: a fight paired with another fight's result or attacks, a file that won't read."""
        replay = read_replay(self.path)
        first, second = replay.fights
        self.assertEqual((first.result, first.damage), ("won", 5))
        self.assertEqual(second.result, "lost")
        self.assertIn("won", first.label())
        self.assertIsInstance(first.real_attacks(), list)
        with self.assertRaises(Exception):
            read_replay(self.folder / "missing.log")

    def test_setup_play_and_simulate(self):
        """Catches: boards not built from the log, a library written to disk, card text lost,
        odds shown as a test of the real game."""
        fight = read_replay(self.path).fights[0]
        before = set(self.folder.iterdir())
        setup = setup_fight(fight.combat, self.cards, {}, {})
        self.assertEqual(set(self.folder.iterdir()), before)   # nothing saved
        self.assertEqual(setup.card_ids["Pebble"], "FAKE_1")
        self.assertEqual(card_lines("Pebble", setup, self.cards), ["Pebble (tier 1, 3/4)", "Taunt. Does a thing"])
        self.assertEqual(card_lines("Nobody", setup, self.cards), ["Nobody"])
        start, steps, end, result = play(setup, 1)
        self.assertTrue(steps)
        stats = simulate(setup, 30, seed=1)
        self.assertEqual(stats.runs, 30)
        text = "\n".join(outcome_lines(stats, fight))
        self.assertIn("not checked against real games", text)
        self.assertIn("NOT SEEN in 30 runs", text)       # the made-up log says 5 damage; the simulator deals 3
        self.assertIn("only shows what is possible", text)
        fight.turn.damage = 3
        self.assertIn("Possible in the simulator", "\n".join(outcome_lines(stats, fight)))

    def test_log_base_stats_reach_every_way_a_fight_is_built(self):
        """Catches: the viewer / overlay fight (setup_fight) or the odds and inbox check (live.odds)
        still using the card file's stats for a card the log shows changed, or no line for the app."""
        from dataclasses import replace as changed
        from autobattle.live import odds
        combat = changed(read_replay(self.path).fights[0].combat, base_stats={"FAKE_1": [9, 9, 2]})
        setup = setup_fight(combat, self.cards, {}, {})
        pebble = setup.minions["Pebble"]
        self.assertEqual((pebble.attack, pebble.health, pebble.tier), (9, 9, 2))
        self.assertEqual(len(setup.notes), 1)
        self.assertIn("using the log", setup.notes[0])
        seen = {}
        with mock.patch("autobattle.live.run_many", lambda minions, *a, **k: seen.update(minions)):
            odds(combat, ScratchLibrary(), self.cards, {}, runs=1)
        self.assertEqual(seen["Pebble"].attack, 9)

    def test_the_damage_limit_reaches_every_way_a_fight_is_simulated(self):
        """Catches: the limit left out of the viewer's fight, its runs, the odds or a Duos fight,
        or a weaker win raised to it."""
        from dataclasses import replace as changed
        from autobattle.duos import simulate_duos
        from autobattle.game_log import DuosCombat
        from autobattle.live import odds
        from autobattle.replay_fight import setup_duos
        plain = read_replay(self.path).fights[0].combat   # its winner deals 3 without a limit
        for cap, dealt in ((2, 2), (50, 3)):
            combat = changed(plain, damage_cap=cap)
            setup = setup_fight(combat, self.cards, {}, {})
            self.assertEqual({play(setup, seed)[3].damage for seed in range(5)} - {0}, {dealt})
            for stats in (simulate(setup, 5, seed=1), odds(combat, ScratchLibrary(), self.cards, {}, runs=5, seed=1)):
                self.assertEqual({damage for (winner, damage) in stats.outcomes if winner}, {dealt})
        duos = DuosCombat(1, 1, "t", (plain.you, plain.you), (plain.opponent, plain.opponent), damage_cap=2)
        stats = simulate_duos(setup_duos(duos, self.cards, {}, {}), 5, seed=1)
        self.assertEqual({damage for (winner, damage) in stats.damage if winner}, {2})

    def test_scratch_library_never_saves(self):
        """Catches: the in-memory library writing a file."""
        library = ScratchLibrary()
        library.save()
        self.assertFalse(library.path.exists())


class FindOutcomeTests(unittest.TestCase):
    """The "Show me a win / loss / tie" search (no window)."""

    def setup_for(self, a, b):
        from autobattle.replay_fight import FightSetup
        minions = {m.name: m for m in [mk("Big", 9, 9), mk("Small", 1, 1), mk("Even", 2, 2)]}
        return FightSetup(minions, Warband("A", 1, [Slot(a)]), Warband("B", 1, [Slot(b)]), {}, {}, {}, [], None)

    def test_finds_the_outcome_that_can_happen_and_says_so_when_it_cannot(self):
        """Catches (owner: "show a scenario where you won, lost, or tied, if possible"): a battle played that
        did not end as asked, a search that never ends, or a missing outcome shown as if found."""
        sure_win = self.setup_for("Big", "Small")
        recording, tried = find_outcome(sure_win, "win", tries=20, seed=1)
        self.assertEqual((recording[3].winner, tried), ("A", 1))
        self.assertEqual(frame_at(recording, 0).total, len(recording[1]) + 1)       # a whole recording, playable
        for outcome in ("loss", "tie"):
            self.assertEqual(find_outcome(sure_win, outcome, tries=25, seed=1), (None, 25))
        tie, _ = find_outcome(self.setup_for("Even", "Even"), "tie", tries=20, seed=1)
        self.assertIsNone(tie[3].winner)
        self.assertFalse(tie[3].error)

    def test_a_stop_ends_the_search_and_a_same_seed_finds_the_same_battle(self):
        """Catches: a closed window still searching; a search that changes between runs of the same seed."""
        setup = self.setup_for("Big", "Small")
        self.assertEqual(find_outcome(setup, "loss", tries=1000, stop=lambda: True), (None, 0))
        first, second = (find_outcome(setup, "win", seed=7)[0] for _ in range(2))
        self.assertEqual([s.text for s in first[1]], [s.text for s in second[1]])


class ViewerHelperTests(unittest.TestCase):
    def test_layout_and_arrow(self):
        """Catches: cards off the canvas, an arrow starting or ending inside the wrong row."""
        from autobattle.gui import battle_view as bv
        self.assertEqual(bv.slot_x(0, 1) + bv.CELL_W / 2, bv.CANVAS_W / 2)
        self.assertLess(bv.slot_x(0, 7), bv.slot_x(1, 7))
        boards = ([1, 2, 3], [1])
        x1, y1, x2, y2 = bv.arrow_points(((0, 2), (1, 0)), boards)
        self.assertEqual(y1, bv.ROW_TOPS[0])                       # your card: its top edge
        self.assertEqual(y2, bv.ROW_TOPS[1] + bv.CELL_H)           # theirs: its bottom edge
        self.assertGreater(y1 - y2, 50)                            # room to see the arrow
        self.assertIsNone(bv.arrow_points(None, boards))


class ViewerWindowTests(unittest.TestCase):
    def test_viewer_plays_steps_and_simulates(self):
        """Catches: the viewer not listing fights, stepping past the ends, the simulate pane
        missing its label, timers left running on close."""
        from autobattle.gui.art_loader import ArtLoader
        from autobattle.gui.battle_view import BattleViewer
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = fake_file(folder.name)
        card_file = Path(folder.name) / "cards.json"
        card_file.write_text(json.dumps(TEXT_CARDS))
        cards = load_cards(card_file)
        root = hidden_root()
        viewer = BattleViewer(root, FakePrompts(), path, first=(1, 2), load=lambda: (cards, {}),
                              art=ArtLoader(Path(folder.name) / "art", fetch=lambda url: b"", threaded=False))
        self.assertTrue(wait_until(root, lambda: viewer.recording is not None), "the fight never loaded")
        self.assertEqual(len(viewer.fights), 2)
        self.assertEqual(viewer.fight_box.current(), 1)
        total = frame_at(viewer.recording, 0).total
        viewer.go(total + 5)
        self.assertEqual(viewer.position, total)
        viewer.go(1)
        self.assertIn("Step 1", viewer.status.get())
        viewer.runs.set("20")
        viewer.mode.set("simulate")
        viewer._mode_changed()
        viewer.run_simulation()
        wait_until(root, lambda: "Simulator odds" in viewer.shown_text(viewer.details))
        self.assertIn("not checked against real games", viewer.shown_text(viewer.details))
        viewer.mode.set("play")
        viewer._mode_changed()
        for wanted in ("win", "loss", "tie"):    # the made-up fight: whichever can come up is played, the rest is said
            viewer.wanted.set(wanted)
            viewer.find_wanted()
            self.assertTrue(wait_until(root, lambda: "tries" in viewer.status.get() or "Found a" in viewer.status.get()))
            self.assertTrue(viewer.find_button.instate(["!disabled"]))
        viewer.destroy()
        self.assertFalse(viewer.alive)


if __name__ == "__main__":
    unittest.main()
