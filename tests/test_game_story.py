"""The game replay: a made-up log read turn by turn, and the replay tab."""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from autobattle import export_folder
from autobattle.models import DataError
from autobattle.game_story import Minion, Seen, Turn, describe_game, describe_turn, read_stories
from tests.helpers import FakePrompts, hidden_root
from tests.test_import import P, entity, ref

ME, SHOP = 7, 15
RIVAL, RIVAL_OUT = 4, 9   # the player you fight, and one who is out after turn 1


def button(entity_id, card, name, target=None):
    aim = ref(*target, SHOP if target[0] < 100 else ME) if target else "0"
    return f"{P}BLOCK_START BlockType=POWER Entity={ref(entity_id, card, name, ME)} EffectCardId=x EffectIndex=0 Target={aim} SubOption=-1"


def shop_minion(entity_id, card, position):
    return entity(entity_id, card, CONTROLLER=SHOP, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=position,
                  ATK=1, HEALTH=1)


def story_log():
    """One game: turn 1 buys from a tavern, refreshes once (two blocks, as the
    game writes them), levels up, sells, then wins a fight; turn 2 loses."""
    return [
        "D 00:00:00.0000000 GameState.DebugPrintGame() - GameType=GT_BATTLEGROUNDS",
        f"{P}CREATE_GAME",
        f"{P}    Player EntityID=2 PlayerID={ME} GameAccountId=[hi=123 lo=4]",
        f"{P}        tag=RESOURCES value=5",
        f"{P}    Player EntityID=3 PlayerID={SHOP} GameAccountId=[hi=0 lo=0]",
        f"D 00:00:00.0000000 GameState.DebugPrintGame() - PlayerID={ME}, PlayerName=Tester",
        # Every player's own (leaderboard) hero, made first; the game keeps its tags current.
        *entity(4, "FAKE_HERO_D", CONTROLLER=SHOP, CARDTYPE="HERO", ZONE="SETASIDE", PLAYER_ID=RIVAL_OUT,
                HEALTH=30, DAMAGE=25, PLAYER_TECH_LEVEL=2, PLAYER_LEADERBOARD_PLACE=3, HERO_POWER=503),
        *entity(5, "FAKE_HERO_A", CONTROLLER=SHOP, CARDTYPE="HERO", ZONE="SETASIDE", PLAYER_ID=ME,
                HEALTH=30, DAMAGE=4, PLAYER_TECH_LEVEL=1, PLAYER_LEADERBOARD_PLACE=2, HERO_POWER=501),
        *entity(6, "FAKE_HERO_B", CONTROLLER=SHOP, CARDTYPE="HERO", ZONE="SETASIDE", PLAYER_ID=RIVAL,
                HEALTH=30, ARMOR=5, PLAYER_TECH_LEVEL=3, PLAYER_LEADERBOARD_PLACE=1, PLAYER_TRIPLES=1,
                HERO_POWER=502),
        # The heroes offered: two in your hand (one is played); one in another hand is not yours.
        *entity(8, "FAKE_HERO_C", CONTROLLER=ME, CARDTYPE="HERO", ZONE="HAND"),
        *entity(9, "FAKE_HERO_A", CONTROLLER=ME, CARDTYPE="HERO", ZONE="HAND"),
        *entity(12, "FAKE_HERO_D", CONTROLLER=SHOP, CARDTYPE="HERO", ZONE="HAND"),
        f"{P}TAG_CHANGE Entity={ref(8, 'FAKE_HERO_C', 'Other Fake', ME)} tag=ZONE value=SETASIDE ",
        f"{P}TAG_CHANGE Entity={ref(9, 'FAKE_HERO_A', 'Captain Fake', ME)} tag=ZONE value=SETASIDE ",
        *entity(10, "FAKE_HERO_A", CONTROLLER=ME, CARDTYPE="HERO", ZONE="PLAY", PLAYER_TECH_LEVEL=1),
        f"{P}TAG_CHANGE Entity={ref(10, 'FAKE_HERO_A', 'Captain Fake', ME)} tag=ZONE value=PLAY ",
        *shop_minion(20, "FAKE_1", 1), *shop_minion(21, "FAKE_2", 2),
        *entity(25, "FAKE_SPELL", CONTROLLER=SHOP, CARDTYPE="BATTLEGROUND_SPELL", ZONE="PLAY", ZONE_POSITION=1),
        f"{P}TAG_CHANGE Entity={ref(25, 'FAKE_SPELL', 'Spark', SHOP)} tag=ZONE value=PLAY ",
        f"{P}TAG_CHANGE Entity={ref(20, 'FAKE_1', 'Pebble', SHOP)} tag=ZONE value=PLAY ",
        f"{P}TAG_CHANGE Entity={ref(21, 'FAKE_2', 'Twig', SHOP)} tag=ZONE value=PLAY ",
        button(90, "FAKE_BUY_BUTTON_IS_NOT_THIS", "Nothing"),     # an unknown button: ignored
        f"{P}BLOCK_END",
        button(91, "TB_BaconShop_DragBuy", "Drag To Buy", (20, "FAKE_1", "Pebble")),
        f"{P}TAG_CHANGE Entity=20 tag=CONTROLLER value={ME} ",
        f"{P}TAG_CHANGE Entity=20 tag=ZONE value=HAND ",
        f"{P}BLOCK_END",
        # One click writes two refresh blocks; the new tavern comes after both.
        button(92, "TB_BaconShop_8p_Reroll_Button", "Refresh"),
        f"{P}BLOCK_END",
        button(92, "TB_BaconShop_8p_Reroll_Button", "Refresh"),
        f"{P}BLOCK_END",
        f"{P}TAG_CHANGE Entity=21 tag=ZONE value=SETASIDE ",
        f"{P}TAG_CHANGE Entity=25 tag=ZONE value=SETASIDE ",
        *shop_minion(22, "FAKE_3", 1), *shop_minion(23, "FAKE_HIDDEN", 2),
        f"{P}TAG_CHANGE Entity={ref(22, 'FAKE_3', 'Moss', SHOP)} tag=ZONE value=PLAY ",
        button(93, "TB_BaconShopTechUp02_Button", "Tavern Tier 2"),
        f"{P}TAG_CHANGE Entity=10 tag=PLAYER_TECH_LEVEL value=2 ",
        f"{P}TAG_CHANGE Entity=5 tag=PLAYER_TECH_LEVEL value=2 ",
        f"{P}TAG_CHANGE Entity=Tester tag=RESOURCES_USED value=3 ",
        f"{P}BLOCK_END",
        button(94, "TB_BaconShop_DragSell", "Drag To Sell", (120, "FAKE_1", "Pebble")),
        f"{P}BLOCK_END",
        # A second refresh as the turn's last action: its tavern must still be listed.
        button(95, "TB_BaconShop_8p_Reroll_Button", "Refresh"),
        f"{P}BLOCK_END",
        f"{P}TAG_CHANGE Entity=22 tag=ZONE value=SETASIDE ",
        f"{P}TAG_CHANGE Entity=23 tag=ZONE value=SETASIDE ",
        *shop_minion(24, "FAKE_4", 1),
        f"{P}TAG_CHANGE Entity={ref(24, 'FAKE_4', 'Reed', SHOP)} tag=ZONE value=PLAY ",
        f"{P}TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_ACTION ",
        f"{P}TAG_CHANGE Entity=24 tag=ZONE value=SETASIDE ",
        f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=2 ",
        # The fight's boards are made once the combat view is on (as in the game).
        *entity(120, "FAKE_1", CONTROLLER=ME, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1, ATK=3, HEALTH=4),
        *entity(130, "FAKE_9", CONTROLLER=SHOP, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1, ATK=2, HEALTH=2),
        *entity(11, "FAKE_HERO_B", CONTROLLER=SHOP, CARDTYPE="HERO", ZONE="PLAY", PLAYER_ID=RIVAL),
        f"{P}TAG_CHANGE Entity={ref(11, 'FAKE_HERO_B', 'Rival Fake', SHOP)} tag=ZONE value=PLAY ",
        f"{P}TAG_CHANGE Entity={ref(130, 'FAKE_9', 'Thorn', SHOP)} tag=ZONE value=PLAY ",
        f"{P}BLOCK_START BlockType=ATTACK Entity={ref(120, 'FAKE_1', 'Pebble', ME)} EffectCardId=x",
        f"{P}    TAG_CHANGE Entity=GameEntity tag=PROPOSED_DEFENDER value=130 ",
        f"{P}BLOCK_END",
        f"{P}TAG_CHANGE Entity=10 tag=ATK value=5 ",
        f"{P}BLOCK_START BlockType=ATTACK Entity={ref(10, 'FAKE_HERO_A', 'Captain Fake', ME)} EffectCardId=x",
        f"{P}BLOCK_END",
        f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=1 ",
        f"{P}TAG_CHANGE Entity=4 tag=DAMAGE value=30 ",   # knocked out in another fight
        # A hero card in your hand after the first fight is not a hero you were offered.
        *entity(14, "FAKE_HERO_E", CONTROLLER=ME, CARDTYPE="HERO", ZONE="HAND"),
        # Turn 2: straight into a fight that is lost.
        f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=2 ",
        f"{P}BLOCK_START BlockType=ATTACK Entity={ref(130, 'FAKE_9', 'Thorn', SHOP)} EffectCardId=x",
        f"{P}    TAG_CHANGE Entity=GameEntity tag=PROPOSED_DEFENDER value=120 ",
        f"{P}BLOCK_END",
        f"{P}TAG_CHANGE Entity=11 tag=ATK value=7 ",
        f"{P}BLOCK_START BlockType=ATTACK Entity={ref(11, 'FAKE_HERO_B', 'Rival Fake', SHOP)} EffectCardId=x",
        f"{P}BLOCK_END",
        f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=1 ",
    ]


class StoryTests(unittest.TestCase):
    def setUp(self):
        self.stories = read_stories(line + "\n" for line in story_log())

    def test_shop_phase(self):
        """Catches: buys/sells/level-ups missed, a refresh click counted twice, a
        tavern listed again after a buy, or an unknown button counted."""
        self.assertEqual(len(self.stories), 1)
        story = self.stories[0]
        self.assertEqual(story.hero, "Captain Fake")
        turn = story.turns[0]
        self.assertEqual(turn.bought, [Seen("Pebble", "FAKE_1")])
        self.assertEqual(turn.sold, [Seen("Pebble", "FAKE_1")])
        self.assertEqual((turn.levelled_to, turn.tier, turn.refreshes), ([2], 2, 2))
        self.assertEqual([[s.name for s in t] for t in turn.taverns],
                         [["Pebble", "Twig"], ["Moss", "FAKE_HIDDEN"], ["Reed"]])

    def test_tavern_spells_and_hero_choice(self):
        """Catches: a tavern's spell missing or on the wrong tavern, a hero you
        were offered missing, or someone else's hero listed as an option."""
        story = self.stories[0]
        self.assertEqual(story.turns[0].tavern_spells, [[Seen("Spark", "FAKE_SPELL")], [], []])
        self.assertIn("  1. Pebble, Twig | spell: Spark", describe_turn(story.turns[0]))
        self.assertEqual(story.hero_options, ["Other Fake", "Captain Fake"])
        text = describe_game(story)
        self.assertIn("Hero: Captain Fake", text)
        self.assertIn("Offered: Other Fake, Captain Fake", text)

    def test_fights(self):
        """Catches: wrong boards, the opponent's hero, the attacks, or who won."""
        first, second = self.stories[0].turns
        self.assertEqual(first.warband, [Minion("Pebble", "FAKE_1", 3, 4)])
        self.assertEqual(first.opponent_warband, [Minion("Thorn", "FAKE_9", 2, 2)])
        self.assertEqual(first.opponent, "Rival Fake")
        self.assertEqual([(a.name, d.name, side) for a, d, side in first.attacks], [("Pebble", "Thorn", "you")])
        self.assertEqual((first.result, first.damage), ("won", 5))
        self.assertEqual((second.number, second.result, second.damage), (2, "lost", 7))
        self.assertEqual(second.attacks[0][2], "opponent")

    def test_every_shop_step_is_kept_in_order_with_gold_and_the_board_after(self):
        """Catches: a shop step lost or out of order, gold before/after wrong, a play or a move missing
        its place, a shop shown without its minions' state, the turn's start/end state missing."""
        lines = story_log()
        at = lines.index(f"{P}TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_ACTION ")
        lines[at:at] = [
            f"{P}BLOCK_START BlockType=PLAY Entity={ref(20, 'FAKE_1', 'Pebble', ME)} EffectCardId=x EffectIndex=0 "
            f"Target=0 SubOption=-1",
            f"{P}    TAG_CHANGE Entity=20 tag=ZONE value=PLAY ",
            f"{P}    TAG_CHANGE Entity=20 tag=ZONE_POSITION value=1 ",
            f"{P}BLOCK_END",
            f"{P}BLOCK_START BlockType=MOVE_MINION Entity={ref(20, 'FAKE_1', 'Pebble', ME)} EffectCardId=x "
            f"EffectIndex=0 Target=0 SubOption=-1",
            f"{P}    TAG_CHANGE Entity=20 tag=ZONE_POSITION value=2 ",
            f"{P}BLOCK_END",
        ]
        turn = read_stories(lines)[0].turns[0]
        self.assertEqual([e["kind"] for e in turn.events],
                         ["shop", "power", "buy", "refresh", "refresh", "shop", "level", "sell", "refresh",
                          "shop", "play", "move"])
        level = turn.events[6]
        self.assertEqual((level["gold"], level["card"]), ([5, 2], "TB_BaconShopTechUp02_Button"))
        buy = turn.events[2]
        self.assertEqual((buy["target"], buy["to"]), ([20, "FAKE_1"], ["HAND", 1]))
        play, move = turn.events[-2:]
        self.assertEqual((play["from"], play["to"], play["board"]), (["HAND", 1], ["PLAY", 1], [[20, "FAKE_1", 1, 1]]))
        self.assertEqual(move["to"], ["PLAY", 2])
        self.assertEqual([m["card_id"] for m in turn.events[0]["minions"]], ["FAKE_1", "FAKE_2"])
        self.assertEqual(turn.events[0]["minions"][0]["attack"], 1)
        self.assertEqual([e["why"] for e in turn.events if e["kind"] == "shop"], ["turn", "refresh", "refresh"])
        self.assertEqual(turn.start["gold"], 5)
        self.assertEqual([m["card_id"] for m in turn.end["board"]], ["FAKE_1"])
        self.assertEqual(turn.end["player"]["RESOURCES_USED"], "3")
        self.assertTrue(all(e["t"] for e in turn.events))

    def test_every_player_at_each_fight_and_the_gold_before_each_refresh(self):
        """Catches: a player missing or read from a fight copy, the wrong opponent number, your gold read
        after the refresh was paid, or the tier of another moment."""
        first, second = self.stories[0].turns
        self.assertEqual([(r.player, r.place, r.role) for r in first.lobby],
                         [(RIVAL, 1, ""), (ME, 2, "you"), (RIVAL_OUT, 3, "")])
        rival = first.lobby[0]
        self.assertEqual((rival.hero, rival.health, rival.armor, rival.tier, rival.triples, rival.hero_power),
                         ("FAKE_HERO_B", 30, 5, 3, 1, 502))
        self.assertEqual(first.lobby[1].health, 26)
        self.assertEqual((first.opponent_player, second.opponent_player), (RIVAL, RIVAL))
        self.assertEqual(first.refresh_log, [[5, 1], [2, 2]])
        self.assertEqual([r.health for r in second.lobby if r.player == RIVAL_OUT], [0])
        # Read from the player's own hero, never a fight copy of it (its name is learnt later, so not compared).
        self.assertIn(replace(rival, hero_name="Rival Fake"), second.lobby)
        self.assertIn("Refreshes: 2 (gold before each: 5, 2)", describe_turn(first)[2])

    def test_text_uses_card_file_names_for_hidden_cards(self):
        """Catches: a hidden card showing its id when the card file knows its name,
        or a part of the turn missing from the text."""
        text = "\n".join(describe_turn(self.stories[0].turns[0], {"FAKE_HIDDEN": "Fern"}))
        for part in ("Moss, Fern", "Bought: Pebble", "Sold: Pebble", "tier 2", "Rival Fake",
                     "you won, 5 damage", "You: Pebble 3/4 attacks Thorn 2/2", "Refreshes: 2"):
            self.assertIn(part, text)
        self.assertIn("Taverns seen:\n  (none seen)", "\n".join(describe_turn(Turn(3))))

    def test_other_game_types_are_skipped(self):
        """Catches: a non-Battlegrounds game turning into a story."""
        lines = [l.replace("GT_BATTLEGROUNDS", "GT_RANKED") for l in story_log()]
        self.assertEqual(read_stories(l + "\n" for l in lines), [])


class ReplayTabTests(unittest.TestCase):
    def test_pick_a_turn(self):
        """Catches: the tab not listing games and turns, or not showing the chosen turn, its players or refreshes."""
        from autobattle.gui.replay_tab import ReplayTab
        stories = read_stories(line + "\n" for line in story_log())
        prompts = FakePrompts()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        log = Path(folder.name) / "Logs" / "Session" / "Power.log"   # must exist: the tab reads the file it lists
        log.parent.mkdir(parents=True)
        log.write_text("")
        tab = ReplayTab(hidden_root(), prompts, logs=lambda: [log],
                        read=lambda path: (stories, None), names=lambda: {"FAKE_HIDDEN": "Fern"},
                        archive=Path(folder.name), cards=dict)
        self.assertEqual(tab.log_choice.get(), "Session/Power.log  [undecided]")
        tab.read_chosen(background=False)
        self.assertEqual(len(tab.tree.get_children("g0")), 2)
        tab.tree.selection_set("g0t0")
        tab.show_selected()
        self.assertIn("Moss, Fern", tab.shown_text())
        # The Opponents and Refreshes pages: every player at the fight, your refreshes with their gold.
        self.assertEqual([row[1] for row in tab.table_rows(tab.lobby)],
                         [f"Player {RIVAL} (fought now)", "You", f"Player {RIVAL_OUT}"])
        self.assertEqual(tab.table_rows(tab.refreshes), [["1", "5", "1"], ["2", "2", "2"]])
        self.assertEqual([tab.pages.tab(page, "text") for page in tab.pages.tabs()],
                         ["Turn", "Opponents", "Refreshes"])
        tab.tree.selection_set("g0")  # the game itself: its hero choice; no turn, so the tables are empty
        tab.show_selected()
        self.assertIn("Offered: Other Fake, Captain Fake", tab.shown_text())
        self.assertEqual((tab.table_rows(tab.lobby), tab.table_rows(tab.refreshes)), ([], []))
        tab.destroy()

    def test_save_a_test_copy_button(self):
        """Catches: the button exporting another log than the chosen one, its result or an
        error not shown, or no log chosen not reported."""
        from autobattle.gui.replay_tab import ReplayTab
        from types import SimpleNamespace
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        asked, prompts = [], FakePrompts()

        def export(path):
            asked.append(path)
            if len(asked) > 1:
                raise DataError("nothing to save")
            return SimpleNamespace(path=Path("exports/copy.log"))
        logs = [Path(folder.name) / "Logs" / name / "Power.log" for name in "AB"]   # must exist (still_there)
        for log in logs:
            log.parent.mkdir(parents=True)
            log.write_text("")
        tab = ReplayTab(hidden_root(), prompts, logs=lambda: logs,
                        read=lambda path: ([], None), archive=Path(folder.name) / "saved", export=export)
        tab.log_choice.set("B/Power.log  [undecided]")
        tab.export_chosen(background=False)
        self.assertEqual(asked, [logs[1]])
        self.assertIn(str(Path("exports")), prompts.infos[0])   # names the folder (the OS's own separator)
        self.assertIn("copy.log", prompts.infos[0])
        tab.export_chosen(background=False)
        self.assertEqual(prompts.errors, ["nothing to save"])
        tab.destroy()

    def test_first_test_copy_in_the_installed_app_offers_a_folder_once(self):
        """Catches: the offer missing, repeated, or the picked folder not saved."""
        from autobattle.gui.replay_tab import ReplayTab
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        pointer = root / "pointer.json"
        picked = root / "picked"
        picked.mkdir()

        class Folders:   # the real functions, aimed at temp places, as the installed app
            offer_due = staticmethod(lambda: export_folder.offer_due(pointer, frozen=True))
            mark_offered = staticmethod(lambda: export_folder.mark_offered(pointer))
            save_choice = staticmethod(lambda f: export_folder.save_choice(f, pointer))
        log = root / "Logs" / "A" / "Power.log"
        log.parent.mkdir(parents=True)
        log.write_text("")
        prompts = FakePrompts(confirms=[True])
        tab = ReplayTab(hidden_root(), prompts, logs=lambda: [log], read=lambda path: ([], None),
                        archive=root / "saved", export=lambda path: __import__("types").SimpleNamespace(path=picked / "x.log"),
                        pick_folder=lambda: str(picked), folders=Folders)
        tab.log_choice.set("A/Power.log  [undecided]")
        tab.export_chosen(background=False)
        tab.export_chosen(background=False)
        self.assertEqual(export_folder.saved_folder(pointer), picked)
        self.assertEqual(prompts.confirms, [])   # one offer only
        tab.destroy()

    def test_mark_logs_and_show_only_undecided(self):
        """Catches: marks not saved or shown, the Show filter ignored, the
        choice jumping to another log after marking, or deleting without asking."""
        from autobattle.gui.replay_tab import ReplayTab
        from autobattle.log_archive import DROP, KEEP, load_decisions
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        archive = Path(folder.name)
        (archive / "B").mkdir()
        prompts = FakePrompts(confirms=[False, True])
        logs = [Path("Logs/A/Power.log"), archive / "B" / "Power.log", Path("Logs/C/Power.log")]
        tab = ReplayTab(hidden_root(), prompts, logs=lambda: logs, read=lambda path: ([], None), archive=archive)
        tab.log_choice.set("B/Power.log  [undecided]")
        tab.mark(DROP)
        self.assertEqual(tab.log_choice.get(), "B/Power.log  [get rid of]")
        tab.log_choice.set("A/Power.log  [undecided]")
        tab.mark(KEEP)
        self.assertEqual(load_decisions(archive), {"A": KEEP, "B": DROP})
        tab.show_choice.set("undecided")
        tab.refresh()
        self.assertEqual(list(tab.log_box.tk.splitlist(tab.log_box.cget("values"))), ["C/Power.log  [undecided]"])
        self.assertIn("1 of 3", tab.status.get())
        tab.delete_dropped()  # answered no
        self.assertTrue((archive / "B").is_dir())
        tab.delete_dropped()
        self.assertFalse((archive / "B").exists())
        tab.destroy()

    def test_read_looks_again_so_a_new_game_needs_no_look_again_press(self):
        """Catches: Read using the list built at start-up, so a game played since then is missing."""
        from autobattle.gui.replay_tab import ReplayTab
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        first, second = (Path(folder.name) / "Logs" / name / "Power.log" for name in ("S1", "S2"))
        for log in (first, second):
            log.parent.mkdir(parents=True)
            log.write_text("")
        found = [first]
        tab = ReplayTab(hidden_root(), FakePrompts(), logs=lambda: list(found),
                        read=lambda path: ([], None), archive=Path(folder.name), games=Path(folder.name) / "g")
        self.assertEqual(tab.labels, ["S1/Power.log  [undecided]"])
        found.append(second)        # a game is played after the app started
        tab.read_chosen(background=False)
        self.assertEqual(tab.labels, ["S1/Power.log  [undecided]", "S2/Power.log  [undecided]"])
        tab.destroy()

    def test_no_logs(self):
        """Catches: a crash instead of a message when no game log exists."""
        from autobattle.gui.replay_tab import ReplayTab
        from autobattle.gui.widgets import guarded
        prompts = FakePrompts()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        tab = ReplayTab(hidden_root(), prompts, logs=lambda: [], archive=Path(folder.name))
        guarded(prompts, tab.read_chosen)()
        self.assertIn("No game log found", prompts.errors[0])
        tab.destroy()
