"""Duos: chained fights, outcome odds, four-board import. The Duos rules are
remembered, not checked against a real log, so these tests pin the rules AS
WRITTEN (autobattle/duos.py switches), not the real game. The log here is made up."""

import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from autobattle import duos
from autobattle.duos import DuosStats, run_duos, simulate_duos
from autobattle.duos_odds import describe, outcome_lines, short_line
from types import SimpleNamespace

from autobattle import live_odds
from autobattle.game_log import Combat, LogReader, LoggedSide
from autobattle.live_odds import OddsBoard, OddsEntry, compact_text, format_line, simulate_entry
from autobattle.replay_fight import DuosSetup
from autobattle.replay_file import read_replay
from autobattle.models import Slot, Warband
from autobattle import vocabulary as V
from tests.helpers import mk
from autobattle.card_file import load_cards
from tests.test_import import FAKE_CARDS, P, entity
from tools.inbox_check import check_file


def teams(a1, a2, b1, b2):
    """Four boards from lists of (attack, health); returns (minions, team_a, team_b)."""
    minions, made = {}, []
    for number, board in enumerate((a1, a2, b1, b2)):
        slots = []
        for i, (attack, health) in enumerate(board):
            name = f"m{number}{i}"
            minions[name] = mk(name, attack, health)
            slots.append(Slot(name))
        made.append(Warband(f"w{number}", 1, slots))
    return minions, tuple(made[:2]), tuple(made[2:])


class FightTests(unittest.TestCase):
    def run_with(self, a1, a2, b1, b2, seed=0, first="team_a"):
        minions, team_a, team_b = teams(a1, a2, b1, b2)
        with mock.patch.object(duos, "FIRST_ATTACKER", first):
            return run_duos(minions, team_a, team_b, rng=random.Random(seed))

    def test_first_board_wins_both(self):
        """Catches: second enemy board never entering, wrong winner, wipe order lost."""
        result = self.run_with([(9, 9)], [(1, 1)], [(1, 1)], [(1, 1)])
        self.assertEqual((result.winner, result.wiped), ("A", ("B1", "B2")))
        self.assertGreater(result.damage, 0)

    def test_second_board_comes_in_against_the_survivors_with_damage_kept(self):
        """Catches: survivors healed or replaced when the teammate's board joins.
        B1 (1/9) is left with 4 health by A1 (5/1, dies); A2 (4/3) can only finish it
        because the 5 damage stays."""
        result = self.run_with([(5, 1)], [(4, 3)], [(1, 9)], [(1, 1)])
        self.assertEqual(result.winner, "A")
        self.assertEqual(result.wiped, ("A1", "B1", "B2"))

    def test_a_team_with_both_boards_wiped_loses(self):
        result = self.run_with([(1, 1)], [(1, 1)], [(9, 9)], [(9, 9)])
        self.assertEqual((result.winner, result.wiped[:2]), ("B", ("A1", "A2")))

    def test_both_teams_wiped_at_once_is_a_tie(self):
        """Catches: a tie scored as a win; each board gone together."""
        result = self.run_with([(9, 1)], [(9, 1)], [(9, 1)], [(9, 1)])
        self.assertEqual(result.winner, None)
        self.assertEqual(len(result.wiped), 4)

    def test_nobody_able_to_attack_is_a_stalled_tie(self):
        result = self.run_with([(0, 5)], [(1, 1)], [(0, 5)], [(1, 1)])
        self.assertEqual((result.winner, result.stalled), (None, True))

    def test_same_seed_same_result(self):
        minions, a, b = teams([(2, 3), (1, 2)], [(3, 3)], [(2, 2)], [(2, 4), (1, 1)])
        results = [run_duos(minions, a, b, rng=random.Random(5)).key for _ in range(2)]
        self.assertEqual(results[0], results[1])

    def test_the_first_attacker_switch_decides_who_swings_first(self):
        """Catches: the switch ignored."""
        for first, label in (("team_a", "A:"), ("team_b", "B:")):
            minions, team_a, team_b = teams([(3, 3)], [], [(3, 3)], [])
            with mock.patch.object(duos, "FIRST_ATTACKER", first):
                result = run_duos(minions, team_a, team_b, rng=random.Random(0), keep_log=True)
            self.assertTrue(result.log[0].startswith(label), result.log[0])


class StartOfCombatTests(unittest.TestCase):
    def attacks(self, again):
        """Attack lines when a survivor with a start-of-combat ping meets the second enemy board."""
        pinger = mk("Pinger", 5, 9, effects=[{"trigger": V.START_OF_COMBAT, "action": V.DAMAGE,
                                              "target": V.ALL_ENEMIES, "amount": 1}])
        minions = {m.name: m for m in (pinger, mk("Weak", 1, 1), mk("Big", 1, 6), mk("Idle", 1, 1))}
        board = lambda name: Warband(name, 1, [Slot(name)])
        with mock.patch.object(duos, "FIRST_ATTACKER", "team_a"), \
                mock.patch.object(duos, "SURVIVORS_START_AGAIN", again):
            result = run_duos(minions, (board("Pinger"), board("Idle")), (board("Weak"), board("Big")),
                              rng=random.Random(0), keep_log=True)
        self.assertEqual(result.winner, "A")
        return len([line for line in result.log if " attacks " in line])

    def test_survivors_start_of_combat_follows_the_switch(self):
        """Catches: the switch ignored (the ping fires again only when it is on)."""
        self.assertEqual(self.attacks(again=True), 1)
        self.assertGreater(self.attacks(again=False), 1)


class OrderTests(unittest.TestCase):
    def test_unknown_order_weighs_both_orders_equally_known_order_is_kept(self):
        """Catches: odds computed for one fixed order when the log did not show it, or a shown
        order overridden. Team A: a strong then a weak board; with it first the fight is won,
        the other way round it is lost against a board that beats the weak one."""
        minions, team_a, team_b = teams([(9, 9)], [(1, 1)], [(5, 5)], [(5, 5)])
        base = DuosSetup(minions, team_a, team_b, order_known_a=True, order_known_b=True)
        unknown = DuosSetup(minions, team_a, team_b)
        flipped = DuosSetup(minions, tuple(reversed(team_a)), team_b, order_known_a=True, order_known_b=True)
        wins = lambda setup: simulate_duos(setup, 400, seed=3).wins_a
        self.assertEqual(wins(base), 400)
        self.assertLess(wins(flipped), 400)
        mixed = simulate_duos(unknown, 2000, seed=3)
        expected = (wins(base) / 400 + wins(flipped) / 400) / 2
        self.assertAlmostEqual(mixed.wins_a / mixed.runs, expected, delta=0.06)
        self.assertEqual(simulate_duos(unknown, 50, seed=5).outcomes, simulate_duos(unknown, 50, seed=5).outcomes)


class StatsTests(unittest.TestCase):
    def test_counts_by_ending_and_describes_them(self):
        minions, a, b = teams([(5, 5)], [(1, 1)], [(2, 2)], [(2, 2)])
        stats = simulate_duos(mock.Mock(minions=minions, team_a=a, team_b=b,
                                        options=lambda: {}), 30, seed=1)
        self.assertEqual(stats.runs, 30)
        self.assertEqual(stats.wins_a + stats.wins_b + stats.ties, 30)
        self.assertEqual(sum(stats.outcomes.values()), 30)
        self.assertEqual(stats.wins_a, 30)
        lines = "\n".join(outcome_lines(stats))
        self.assertIn("your first board wins both", lines)
        self.assertIn("start-of-combat effects are a guess", lines)
        self.assertIn("runs", short_line(stats))

    def test_describe_each_shape(self):
        self.assertIn("your first board wins both", describe(("A", ("B1", "B2"), False)))
        self.assertIn("your first board loses, your second board finishes",
                      describe(("A", ("A1", "B1", "B2"), False)))
        self.assertIn("their first board wins both", describe(("B", ("A1", "A2"), False)))
        self.assertIn("Tie", describe((None, (), True)))
        self.assertIn("boards wiped in order", describe(("A", ("A1", "B1", "A2", "B2"), False)))

    def test_merge_adds_up(self):
        one, two = DuosStats(), DuosStats()
        minions, a, b = teams([(5, 5)], [], [(1, 1)], [])
        for stats in (one, two):
            stats.add(run_duos(minions, a, b, rng=random.Random(1)))
        one.merge(two)
        self.assertEqual((one.runs, one.wins_a), (2, 2))


ME, MATE, FACING, FACING_MATE, DUMMY = 3, 4, 7, 6, 11   # player numbers, as in a real Duos log
G = "D 00:00:00.0000000 GameState.DebugPrintGame() - "


def player_block(number, account, tags):
    return [f"{P}    Player EntityID={number + 5} PlayerID={number} GameAccountId=[hi={account} lo=0]",
            f"{P}        tag=CONTROLLER value={number}",
            *[f"{P}        tag={tag} value={value}" for tag, value in tags]]


def copy_group(hero_id, number, minions, hand=(), power=True, placeholder=False):
    """One other player's board copy, shaped as the game writes it at combat start: hero (born SETASIDE,
    PLAYER_ID = that player), hero power, then hand cards (each with the Badsong enchantment) and board
    minions, each followed by its COPIED_FROM_ENTITY_ID change. minions/hand: (attack, health) lists.
    placeholder: a blank copy at the end of the group, as the game writes another player's hidden enchantment."""
    lines = entity(hero_id, f"FAKE_HERO_{number}", CONTROLLER=ME, CARDTYPE="HERO", PLAYER_ID=number, HEALTH=30,
                   ZONE="SETASIDE", PLAYER_TECH_LEVEL=2, ARMOR=5)
    if power:
        lines += entity(hero_id + 1, "FAKE_POWER", CONTROLLER=ME, CARDTYPE="HERO_POWER", ZONE="SETASIDE")
    next_id = hero_id + 2
    for in_hand, board in ((True, hand), (False, minions)):
        for attack, health in board:
            lines += entity(next_id, "FAKE_2", CONTROLLER=ME, CARDTYPE="MINION", ATK=attack, HEALTH=health,
                            ZONE="SETASIDE", TECH_LEVEL=1)
            lines.append(f"{P}    TAG_CHANGE Entity={next_id} tag=COPIED_FROM_ENTITY_ID value={9000 + next_id} ")
            if in_hand:
                lines += entity(next_id + 1, "", ZONE="SETASIDE", CONTROLLER=ME)
                lines += [f"{P}    SHOW_ENTITY - Updating Entity={next_id + 1} CardID=TB_BaconShopBadsongE",
                          f"{P}        tag=CARDTYPE value=ENCHANTMENT", f"{P}        tag=ATTACHED value={next_id}",
                          f"{P}        tag=ZONE value=SETASIDE", f"{P}        tag=CONTROLLER value={ME}"]
                next_id += 1
            next_id += 1
    if placeholder:
        lines += entity(next_id, "", ZONE="SETASIDE", CONTROLLER=ME)
    return lines


def duos_log(first=1, mate_tag=True, facing=FACING, late=False, game="GT_BATTLEGROUNDS_DUO", result=None,
             mate_hero=None, after=()):
    """A made-up Duos game with the real log's tag names and order: the tags sit in the Player block at
    CREATE_GAME; at combat start the game writes board copies of the other three players (opponent,
    teammate, opponent's teammate) and then copies of your own minions, before the first action.
    late: the last group is only written after the first action. result: "lost"/"won" adds a hero attack.
    first=None: no "fights first" flag in your Player block (the game's dump after a reconnect leaves out a 0);
    mate_hero: the flag on your teammate's own hero entity ("1"/"0"/None = absent). after: lines written after
    the first action (the real fight entities, see fight_lines)."""
    other = FACING_MATE if facing == FACING else FACING
    tags = [("NEXT_OPPONENT_PLAYER_ID", facing), *([("BACON_DUO_TEAMMATE_PLAYER_ID", MATE)] if mate_tag else []),
            *([("BACON_DUO_PLAYER_FIGHTS_FIRST_NEXT_COMBAT", first)] if first is not None else []),
            ("NEXT_OPPONENT_TEAMMATE_PLAYER_ID", other)]
    lines = [f"{G}BuildNumber=4242", f"{G}GameType={game}", f"{P}CREATE_GAME",
             *player_block(ME, 1, tags), *player_block(DUMMY, 0, []),
             f"{G}PlayerID={ME}, PlayerName=FakeMe#1", f"{G}PlayerID={DUMMY}, PlayerName=FakeDummy",
             *entity(100, "FAKE_HERO_3", CONTROLLER=ME, CARDTYPE="HERO", ZONE="PLAY", PLAYER_ID=ME,
                     PLAYER_TECH_LEVEL=3, HEALTH=30),
             *entity(101, "FAKE_2", CONTROLLER=ME, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1,
                     ATK=3, HEALTH=3, TECH_LEVEL=1),
             *entity(110, "FAKE_HERO_4", CONTROLLER=ME, CARDTYPE="HERO", ZONE="SETASIDE", PLAYER_ID=MATE,
                     **({} if mate_hero is None else {"BACON_DUO_PLAYER_FIGHTS_FIRST_NEXT_COMBAT": mate_hero})),
             f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=2 "]
    groups = [copy_group(200, facing, [(4, 4)], hand=[(9, 9)], placeholder=True), copy_group(210, MATE, [(2, 2)]),
              copy_group(220, other, [(1, 1)])]
    for group in groups[:2 if late else 3]:
        lines += group
    lines += [*entity(230, "FAKE_2", CONTROLLER=ME, CARDTYPE="MINION", ATK=3, HEALTH=3, ZONE="SETASIDE"),
              f"{P}    TAG_CHANGE Entity=230 tag=COPIED_FROM_ENTITY_ID value=101 ",
              f"{P}BLOCK_START BlockType=TRIGGER Entity=Player3 EffectCardId=x"]
    if late:
        lines += ["D 00:00:00.0000000 GameState.DebugPrintPower() - BLOCK_END", *groups[2],
                  f"{P}BLOCK_START BlockType=TRIGGER Entity=Player3 EffectCardId=x"]
    lines += list(after)
    if result:
        winner = DUMMY if result == "lost" else ME
        lines += entity(300, "FAKE_HERO_9", CONTROLLER=winner, CARDTYPE="HERO", ZONE="PLAY", ATK=2)
        lines += [f"{P}BLOCK_START BlockType=ATTACK Entity=[entityName=Fake id=300 zone=PLAY zonePos=0 "
                  f"cardId=FAKE_HERO_9 player={winner}] EffectCardId=x",
                  f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=1 "]
    return "\n".join(lines) + "\n"


class ImportTests(unittest.TestCase):
    def read(self, text):
        reader = LogReader()
        for line in text.splitlines(True):
            reader.feed(line)
        return reader

    @staticmethod
    def stats(boards):
        return [[(m.attack, m.health) for m in side.minions] for side in boards]

    def test_four_boards_are_read_from_the_copies_in_fight_order(self):
        """Catches: the teammate or an opponent board missing, boards mixed up by controller (the game puts
        two boards under one controller), a hand card counted as a board minion."""
        reader = self.read(duos_log())
        self.assertEqual(len(reader.duos), 1)
        fight = reader.duos[0]
        self.assertEqual(self.stats(fight.you), [[(3, 3)], [(2, 2)]])
        self.assertEqual(self.stats(fight.opponent), [[(4, 4)], [(1, 1)]])
        self.assertEqual(len(fight.opponent[0].hand), 1)     # the 9/9 in hand is not on the board
        self.assertEqual((fight.order_known_you, fight.order_known_opponent, fight.you_first), (True, True, True))
        (combat,) = reader.combats
        self.assertEqual((combat.you.hero_card, combat.opponent.hero_card), ("FAKE_HERO_3", "FAKE_HERO_7"))
        self.assertFalse(combat.teams_unread)

    def test_the_fights_first_flag_puts_your_teammate_first(self):
        """Catches: always putting yourself first (the real flag is 1 or 0 each combat)."""
        fight = self.read(duos_log(first=0)).duos[0]
        self.assertEqual(self.stats(fight.you), [[(2, 2)], [(3, 3)]])
        self.assertFalse(fight.you_first)

    def test_a_later_change_of_the_flag_by_player_name_wins_over_the_block(self):
        text = duos_log(first=1).replace(
            f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=2 ",
            f"{P}TAG_CHANGE Entity=FakeMe#1 tag=BACON_DUO_PLAYER_FIGHTS_FIRST_NEXT_COMBAT value=0 \n"
            f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=2 ")
        self.assertFalse(self.read(text).duos[0].you_first)

    def test_the_opponent_named_by_the_next_opponent_tag_enters_first(self):
        fight = self.read(duos_log(facing=FACING_MATE)).duos[0]
        self.assertEqual(self.stats(fight.opponent), [[(4, 4)], [(1, 1)]])   # copy groups follow the tag's player
        self.assertEqual([s.hero_card for s in fight.opponent], ["FAKE_HERO_6", "FAKE_HERO_7"])

    def test_no_teammate_tag_records_no_duos_fight_and_flags_the_combat(self):
        """Catches: a Duos game whose teams could not be told apart becoming an ordinary solo fight
        (its odds would be shown as the team's)."""
        text = duos_log(mate_tag=False) + f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=1 \n"
        reader = self.read(text)
        self.assertEqual(reader.duos, [])
        self.assertEqual([c.teams_unread for c in reader.combats], [True])

    def test_copies_written_after_the_first_action_are_waited_for(self):
        """Catches: freezing a half-read start (the last board copy not written yet)."""
        reader = LogReader()
        lines = duos_log(late=True).splitlines(True)
        cut = next(i for i, line in enumerate(lines) if "BLOCK_END" in line)
        for line in lines[:cut]:
            reader.feed(line)
        self.assertEqual((reader.duos, reader.combats), ([], []))   # nothing guessed yet
        for line in lines[cut:]:
            reader.feed(line)
        self.assertEqual((len(reader.duos), len(reader.combats)), (1, 1))
        self.assertFalse(reader.combats[0].teams_unread)

    def test_solo_games_record_no_duos_fight(self):
        self.assertEqual(self.read(duos_log(game="GT_BATTLEGROUNDS")).duos, [])


class HookTests(unittest.TestCase):
    def test_overlay_line_for_a_duos_fight(self):
        """Catches: a Duos fight shown as the two-board solo odds, a "real:" part added, the
        stats of the two kinds mixed in the stepped snapshots."""
        minions, team_a, team_b = teams([(5, 5)], [(1, 1)], [(2, 2)], [(2, 2)])
        side = LoggedSide(1, "H")
        combat = Combat(1, 1, "t", side, side)
        duos_combat = SimpleNamespace(game=1, number=1)
        reader = SimpleNamespace(duos=[duos_combat], card_names={}, stories=[])
        jobs = []
        board = OddsBoard({}, {}, lambda entry, fight, names: jobs.append((entry, fight)))
        board.update([combat], reader, 0)
        (entry, sent), = jobs
        self.assertTrue(entry.duos)
        self.assertIs(sent, duos_combat)
        with mock.patch.object(live_odds, "setup_duos",
                               lambda *a: DuosSetup(minions, team_a, team_b)):
            simulate_entry(entry, sent, {}, {}, stages=(5, 10), seed=1)
        self.assertEqual((entry.state, entry.stats.runs), ("done", 15))
        line = format_line(entry)
        self.assertIn("Duos you win 100%", line)
        self.assertNotIn("unchecked", line)
        self.assertNotIn("real:", line)

    def test_the_overlay_path_reads_a_duos_log_written_in_pieces_and_gets_team_odds(self):
        """Catches: the overlay's follower (StoryReader, polled as the game writes) showing 'teams not read'
        or solo odds for a real-shaped Duos start."""
        from autobattle.game_story import StoryReader
        from autobattle.live import LogFollower
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "Power.log"
        lines = duos_log().splitlines(True)
        path.write_text("".join(lines[:30]))
        follower = LogFollower(path, StoryReader)
        jobs = []
        board = OddsBoard({}, {}, lambda entry, fight, names: jobs.append((entry, fight)))
        board.update(follower.poll(), follower.reader, follower.behind)
        self.assertEqual(jobs, [])     # the start is not all written yet
        with open(path, "a") as log:
            log.write("".join(lines[30:]))
        board.update(follower.poll(), follower.reader, follower.behind)
        (entry, sent), = jobs
        self.assertTrue(entry.duos)
        self.assertFalse(entry.unread)
        self.assertEqual(len(sent.you), 2)

    def test_the_second_look_keeps_the_first_estimate_until_it_has_two_steps_and_is_marked(self):
        """Catches: a half-run second look (200 runs) replacing a finished first estimate; the new numbers shown
        without the mark (the reader cannot tell them from the first estimate); a stopped second look wiping it."""
        minions, team_a, team_b = teams([(5, 5)], [(1, 1)], [(2, 2)], [(2, 2)])
        entry = OddsEntry(1, 1, "H", duos=True)
        with mock.patch.object(live_odds, "setup_duos", lambda *a: DuosSetup(minions, team_a, team_b)):
            simulate_entry(entry, SimpleNamespace(), {}, {}, stages=(5, 10), seed=1)
            first = entry.stats
            self.assertEqual((first.runs, entry.refined), (15, ""))
            self.assertFalse(compact_text([entry]).endswith(")"))
            look = SimpleNamespace(stage="fight start")
            simulate_entry(entry, look, {}, {}, stages=(5, 10), seed=1, stop=lambda: True)   # ends after step one
            self.assertIs(entry.stats, first)
            simulate_entry(entry, look, {}, {}, stages=(5, 10), seed=1)
        self.assertIsNot(entry.stats, first)
        self.assertEqual((entry.stats.runs, entry.refined), (15, "fight start"))
        self.assertTrue(compact_text([entry]).endswith(" (fight start)"))
        self.assertTrue(format_line(entry).endswith(" (fight start)"))

    def test_a_refined_fight_runs_the_newest_entry_again_once_and_waits_while_behind(self):
        """Catches: the second look lost (the log was still being caught up), run twice, run for an old
        combat, or run for a solo fight."""
        side = LoggedSide(1, "H")
        reader = SimpleNamespace(duos=[SimpleNamespace(game=1, number=2)], refined=[], card_names={}, stories=[])
        jobs = []
        board = OddsBoard({}, {}, lambda entry, fight, names: jobs.append(fight))
        board.update([Combat(1, 2, "t", side, side)], reader, 0)
        reader.refined += [SimpleNamespace(game=1, number=1, stage="fight start"),    # an older fight
                           SimpleNamespace(game=1, number=2, stage="fight start"),
                           SimpleNamespace(game=1, number=2, stage="board in")]
        board.update([], reader, 5)
        self.assertEqual(len(jobs), 1)                    # behind: waits
        board.update([], reader, 0)
        self.assertEqual([getattr(j, "stage", "") for j in jobs], ["", "board in"])   # the latest only
        board.update([], reader, 0)
        self.assertEqual(len(jobs), 2)                    # handled once

    def test_solo_fights_in_a_duos_log_without_four_boards_stay_solo(self):
        side = LoggedSide(1, "H")
        reader = SimpleNamespace(duos=[], card_names={}, stories=[])
        jobs = []
        board = OddsBoard({}, {}, lambda entry, fight, names: jobs.append(entry))
        board.update([Combat(1, 1, "t", side, side)], reader, 0)
        self.assertFalse(jobs[0].duos)

    def test_replay_file_pairs_each_fight_with_its_duos_boards(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "Power.log"
        path.write_text(duos_log())
        fights = read_replay(path).fights
        self.assertEqual(len(fights), 1)
        self.assertEqual(len(fights[0].duos.you), 2)

    def test_replay_file_pairs_the_fight_with_its_latest_real_values(self):
        """Catches: the replay and the inbox check still using the start copies once the real fight entities
        were read."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "Power.log"
        path.write_text(duos_log(after=fight_lines()))
        (fight,) = read_replay(path).fights
        self.assertEqual((fight.duos.stage, fight.duos.opponent[0].minions[0].attack), ("board in", 44))

    def test_inbox_check_judges_a_duos_fight_as_a_team_fight(self):
        """Catches: Duos fights checked as solo only; a crash on the four-board path; the real team
        result (the log's hero attack) not compared."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "cards.json").write_text(json.dumps(FAKE_CARDS))
        (Path(folder.name) / "Power.log").write_text(duos_log(result="lost"))
        cards = load_cards(Path(folder.name) / "cards.json")
        (check,) = check_file(Path(folder.name) / "Power.log", cards, {}, runs=20)
        self.assertTrue(check.team)
        self.assertEqual((check.actual, check.actual_damage), ("lost", 2))
        self.assertIn("real: lost, 2 damage; team fight", check.line())
        self.assertIsNotNone(check.possible)


def fight_lines(first_mine=ME, real=(44, 45, 7), same_as_copy=False, later=True):
    """What the game writes a few seconds into the fight, as the real log does: the Player tags that name the
    board now fighting, the real minions (each tagged COPIED_FROM_ENTITY_ID = its start copy), a hidden player
    enchantment revealed from its blank copy, then the next top-level block (start of combat begins there);
    after it a start-of-combat result (never to be taken) and the opposing team's second board entering.
    real: attack, health, counter of the opposing first board's minion (copy: 4/4, no counter)."""
    attack, health, counter = (4, 4, 0) if same_as_copy else real
    lines = [f"{P}    TAG_CHANGE Entity=FakeMe#1 tag=BACON_CURRENT_COMBAT_PLAYER_ID value={first_mine} ",
             f"{P}    TAG_CHANGE Entity=FakeDummy tag=BACON_CURRENT_COMBAT_PLAYER_ID value={FACING} ",
             *entity(300, "FAKE_2", CONTROLLER=DUMMY, CARDTYPE="MINION", ZONE="PLAY", ATK=attack, HEALTH=health,
                     TAG_SCRIPT_DATA_NUM_1=counter),
             f"{P}    TAG_CHANGE Entity=300 tag=COPIED_FROM_ENTITY_ID value=204 "]
    if not same_as_copy:
        lines += [*entity(301, "FAKE_ENCH", CONTROLLER=DUMMY, CARDTYPE="ENCHANTMENT", ZONE="PLAY", ATTACHED=8,
                          TAG_SCRIPT_DATA_NUM_1=5, TAG_SCRIPT_DATA_NUM_2=6),
                  f"{P}    TAG_CHANGE Entity=301 tag=COPIED_FROM_ENTITY_ID value=205 ",
                  f"{P}    TAG_CHANGE Entity=101 tag=ATK value=5 "]   # your own minion, buffed the same way
    lines += [f"{P}BLOCK_START BlockType=TRIGGER Entity=Player3 EffectCardId=x",
              f"{P}    TAG_CHANGE Entity=300 tag=ATK value=90 "]
    if later:
        lines += [f"{P}    TAG_CHANGE Entity=FakeDummy tag=BACON_CURRENT_COMBAT_PLAYER_ID value={FACING_MATE} ",
                  *entity(310, "FAKE_2", CONTROLLER=DUMMY, CARDTYPE="MINION", ZONE="PLAY", ATK=8, HEALTH=8),
                  f"{P}    TAG_CHANGE Entity=310 tag=COPIED_FROM_ENTITY_ID value=222 ",
                  f"{P}BLOCK_START BlockType=TRIGGER Entity=Player3 EffectCardId=x"]
    return lines


class FightStartTests(unittest.TestCase):
    def read(self, text):
        reader = LogReader()
        for line in text.splitlines(True):
            reader.feed(line)
        return reader

    @staticmethod
    def minion(side, index=0):
        m = side.minions[index]
        return m.attack, m.health, m.values

    def test_real_values_replace_the_copies_at_the_start_and_when_a_board_enters(self):
        """Catches: the copy's stale counter or missing player buff staying (the odds then ignore them),
        a start-of-combat result taken too (our simulator runs those itself: double counted), the first
        refined fight changed afterwards, the boards that have not entered yet touched."""
        reader = self.read(duos_log(after=fight_lines()))
        (base,) = reader.duos
        self.assertEqual(self.minion(base.opponent[0]), (4, 4, []))
        first, second = reader.refined
        self.assertEqual((first.stage, second.stage), ("fight start", "board in"))
        self.assertEqual(self.minion(first.opponent[0]), (44, 45, [7, 0]))        # not the 90 written after the block
        self.assertEqual(self.minion(first.you[0]), (5, 3, []))                # your own board, same rule
        self.assertEqual(self.minion(first.opponent[1]), (1, 1, []))           # not entered yet: still the copy
        self.assertEqual(self.minion(second.opponent[1]), (8, 8, []))
        self.assertEqual(self.minion(second.opponent[0]), (44, 45, [7, 0]))
        # a hidden player enchantment of the facing player: its values go to that board for later summons
        self.assertEqual(first.opponent[0].player_cards[-1], {"card": "FAKE_ENCH", "kind": V.PLAYER_ENCHANTMENT,
                                                              "values": [5, 6]})
        self.assertEqual(first.opponent[1].player_cards, base.opponent[1].player_cards)
        self.assertEqual(len(base.opponent[0].player_cards), 1)               # the start copies were not changed

    def test_nothing_is_refined_when_the_real_entities_equal_the_copies(self):
        """Catches: a second run (CPU, a "(fight start)" mark) for a fight where nothing differed."""
        self.assertEqual(self.read(duos_log(after=fight_lines(same_as_copy=True, later=False))).refined, [])

    def test_the_boards_that_fight_first_come_from_the_fight_not_only_the_flag(self):
        """Catches: a wrong flag keeping the wrong board first for the whole odds."""
        reader = self.read(duos_log(first=1, after=fight_lines(first_mine=MATE, later=False)))
        first = reader.refined[0]
        self.assertEqual((first.you_numbers, first.you_first, first.order_known_you), ((str(MATE), str(ME)), False, True))
        self.assertEqual(self.minion(first.you[1]), (3, 3, []))               # your own board is second: not entered

    def test_after_a_reconnect_the_order_comes_from_the_heroes(self):
        """Catches: no flag in your Player block (the dump leaves out a 0) read as "order unknown"; a hero's
        flag of a board copy read instead of the real hero's."""
        mate_first = self.read(duos_log(first=None, mate_hero="1")).duos[0]
        self.assertEqual((mate_first.you_first, mate_first.order_known_you), (False, True))
        unknown = self.read(duos_log(first=None)).duos[0]
        self.assertEqual((unknown.you_first, unknown.order_known_you), (True, False))
        yours = self.read(duos_log(first=0, mate_hero="1")).duos[0]       # the player tag wins when it is there
        self.assertFalse(yours.you_first)
