"""Board import from a game log. The log here is made up: same line format as
the game's Power.log, invented card ids and names."""

import json
import os
import platform
import random
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from autobattle import vocabulary as V
from autobattle.combat import Battle
from autobattle import log_stats
from autobattle.game_log import LoggedSide, LogReader, read_combats
from autobattle.card_file import CardInfo, load_cards, minion_from_card
from autobattle.importer import (auto_match, find_logs, import_combat, minion_from_log, to_warband,
                                 unmapped_cards)
from autobattle.library import Library
from autobattle.replay_fight import setup_fight
from autobattle.models import PlayerCard, DataError, Slot, Warband, validate_warband
from tests.helpers import mk

# A made-up card file in the community format (only the fields the app reads).
FAKE_CARDS = [
    {"id": "FAKE_1", "name": "Card One", "type": "MINION", "techLevel": 2, "attack": 2,
     "health": 3, "races": ["MECHANICAL"], "mechanics": ["TAUNT", "DEATHRATTLE"], "text": "x",
     "isBattlegroundsPoolMinion": True},
    {"id": "FAKE_1_G", "name": "Card One", "type": "MINION", "techLevel": 2, "attack": 4,
     "health": 6, "races": ["MECHANICAL"], "battlegroundsNormalDbfId": 1},
    {"id": "FAKE_2", "name": "Card Two", "type": "MINION", "techLevel": 1, "attack": 1,
     "health": 1, "races": ["ALL"]},
    {"id": "FAKE_3", "name": "Card Three", "type": "MINION", "techLevel": 3, "attack": 2,
     "health": 2},
    {"id": "FAKE_POWER", "name": "Card Power", "type": "HERO_POWER", "text": "Does a thing."},
    {"id": "FAKE_TRINKET", "name": "Card Trinket", "type": "BATTLEGROUND_TRINKET"},
    {"id": "FAKE_BUFF", "name": "Card Charm", "type": "ENCHANTMENT", "text": "<b>Deathrattle:</b> X."},
    {"id": "FAKE_9", "name": "Not a minion in the file", "type": "ENCHANTMENT"},
    {"id": "FAKE_MARK", "name": "Card Mark", "type": "ENCHANTMENT", "text": "Marked."},
    {"id": "FAKE_RULE", "name": "Card Rule", "type": "SPELL", "text": "Wakes a thing.", "dbfId": 901},
    {"id": "FAKE_GOD", "name": "Card God", "type": "MINION", "attack": 1, "health": 1, "dbfId": 902},
    {"name": "no id, skipped"},
]

P = "D 00:00:01.0000000 GameState.DebugPrintPower() - "
SHADOW = "D 00:00:01.0000000 PowerTaskList.DebugPrintPower() - "


def ref(entity_id, card, name, player):
    return f"[entityName={name} id={entity_id} zone=PLAY zonePos=1 cardId={card} player={player}]"


def entity(entity_id, card, **tags):
    lines = [f"{P}    FULL_ENTITY - Creating ID={entity_id} CardID={card}"]
    lines += [f"{P}        tag={tag} value={value}" for tag, value in tags.items()]
    return lines


def board_lines():
    """Two heroes and three minions in play, plus one in hand that must be ignored."""
    return [
        *entity(10, "FAKE_HERO_A", CONTROLLER=7, CARDTYPE="HERO", ZONE="PLAY", PLAYER_TECH_LEVEL=3,
                HEALTH=30, DAMAGE=12, ARMOR=4),
        *entity(11, "FAKE_HERO_B", CONTROLLER=15, CARDTYPE="HERO", ZONE="PLAY", PLAYER_TECH_LEVEL=2),
        *entity(20, "FAKE_1", CONTROLLER=7, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=2,
                ATK=3, HEALTH=4, TAUNT=1, TECH_LEVEL=2),
        *entity(21, "FAKE_2", CONTROLLER=7, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1,
                ATK=1, HEALTH=1, TECH_LEVEL=1, MODULAR_ENTITY_PART_1=5553),  # one part tag: not made of parts
        *entity(22, "FAKE_9", CONTROLLER=7, CARDTYPE="MINION", ZONE="HAND", ATK=5, HEALTH=5),
        *entity(23, "FAKE_8", CONTROLLER=7, CARDTYPE="MINION", ZONE="SETASIDE", ATK=7, HEALTH=7),
        # Player-owned cards, things attached to minions, counters.
        *entity(40, "FAKE_POWER", CONTROLLER=7, CARDTYPE="HERO_POWER", ZONE="PLAY",
                TAG_SCRIPT_DATA_NUM_1=3),
        *entity(41, "FAKE_TRINKET", CONTROLLER=7, CARDTYPE="BATTLEGROUND_TRINKET", ZONE="PLAY"),
        # A tavern spell played before combat waits as a secret; one in hand is not a player card.
        *entity(84, "FAKE_SPELL", CONTROLLER=7, CARDTYPE="BATTLEGROUND_SPELL", ZONE="SECRET"),
        *entity(85, "FAKE_SPELL_HAND", CONTROLLER=7, CARDTYPE="BATTLEGROUND_SPELL", ZONE="HAND"),
        # A hero power still locked ("unlocks on turn 7") does nothing yet: not imported.
        *entity(86, "FAKE_LOCKED", CONTROLLER=7, CARDTYPE="HERO_POWER", ZONE="PLAY", LOCK_VISUAL=1),
        *entity(42, "FAKE_RULE", CONTROLLER=15, CARDTYPE="SPELL", ZONE="SECRET",
                TAG_SCRIPT_DATA_NUM_1=3, TAG_SCRIPT_DATA_NUM_2=5, TAG_SCRIPT_DATA_NUM_3=7,
                BACON_EVOLUTION_CARD_ID=902),
        *entity(43, "FAKE_GROWTH", CONTROLLER=7, CARDTYPE="ENCHANTMENT", ZONE="PLAY",
                ATTACHED=2, TAG_SCRIPT_DATA_NUM_1=39),
        *entity(44, "FAKE_SYSTEM", CONTROLLER=7, CARDTYPE="ENCHANTMENT", ZONE="PLAY", ATTACHED=2),
        *entity(45, "FAKE_BUFF", CONTROLLER=7, CARDTYPE="ENCHANTMENT", ZONE="PLAY",
                ATTACHED=20, TAG_SCRIPT_DATA_NUM_1=2, TAG_SCRIPT_DATA_NUM_2=1),
        *entity(46, "FAKE_BUFF", CONTROLLER=7, CARDTYPE="ENCHANTMENT", ZONE="PLAY",
                ATTACHED=20, TAG_SCRIPT_DATA_NUM_1=2, TAG_SCRIPT_DATA_NUM_2=1),
        *entity(47, "FAKE_BUFF", CONTROLLER=7, CARDTYPE="ENCHANTMENT", ZONE="GRAVEYARD",
                ATTACHED=20, TAG_SCRIPT_DATA_NUM_1=5),
        # A marker whose text does not look like it acts (made only if the catalog lists it).
        *entity(49, "FAKE_MARK", CONTROLLER=7, CARDTYPE="ENCHANTMENT", ZONE="PLAY", ATTACHED=21),
        # On a minion that is set aside: neither a slot's nor the player's.
        *entity(48, "FAKE_ASIDE", CONTROLLER=7, CARDTYPE="ENCHANTMENT", ZONE="PLAY",
                ATTACHED=23, TAG_SCRIPT_DATA_NUM_1=99),
        *entity(30, "FAKE_3", CONTROLLER=15, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1,
                ATK=2, HEALTH=5, DAMAGE=2, KEYWORD_RESILIENT=1, TECH_LEVEL=3,
                MODULAR_ENTITY_PART_1=5551, MODULAR_ENTITY_PART_2=5552),  # made of two parts
    ]


def fake_log(game_type="GT_BATTLEGROUNDS"):
    return "\n".join([
        "D 00:00:00.0000000 GameState.DebugPrintGame() - BuildNumber=4242",
        f"D 00:00:00.0000000 GameState.DebugPrintGame() - GameType={game_type}",
        f"{P}CREATE_GAME",
        f"{P}    Player EntityID=2 PlayerID=7 GameAccountId=[hi=123 lo=4]",
        f"{P}    Player EntityID=3 PlayerID=15 GameAccountId=[hi=0 lo=0]",
        "D 00:00:00.0000000 GameState.DebugPrintGame() - PlayerID=7, PlayerName=FakeMe#1",
        "D 00:00:00.0000000 GameState.DebugPrintGame() - PlayerID=15, PlayerName=FakeFirst",
        *board_lines(),
        # Gem bonuses sit on players, by name. Yours by your name; the opponent's
        # player points at its hero (11). A player on another hero is ignored.
        f"{P}TAG_CHANGE Entity=FakeMe#1 tag=BACON_BLOODGEMBUFFATKVALUE value=2 ",
        f"{P}TAG_CHANGE Entity=FakeMe#1 tag=BACON_BLOODGEMBUFFHEALTHVALUE value=3 ",
        f"{P}TAG_CHANGE Entity=FakeMe#1 tag=TAVERN_SPELL_ATTACK_INCREASE value=2 ",
        f"{P}TAG_CHANGE Entity=FakeMe#1 tag=TAVERN_SPELL_HEALTH_INCREASE value=1 ",
        f"{P}TAG_CHANGE Entity=FakeOther tag=HERO_ENTITY value=11 ",
        f"{P}TAG_CHANGE Entity=FakeOther tag=BACON_BLOODGEMBUFFATKVALUE value=4 ",
        f"{P}TAG_CHANGE Entity=FakeStale tag=HERO_ENTITY value=99 ",
        f"{P}TAG_CHANGE Entity=FakeFirst tag=BACON_BLOODGEMBUFFATKVALUE value=7 ",  # an earlier opponent
        f"{P}TAG_CHANGE Entity=FakeStale tag=BACON_BLOODGEMBUFFHEALTHVALUE value=9 ",
        f"{P}TAG_CHANGE Entity={ref(20, 'FAKE_1', 'Fake One', 7)} tag=ATK value=6 ",
        f"{SHADOW}TAG_CHANGE Entity={ref(20, 'FAKE_1', 'Fake One', 7)} tag=ATK value=50 ",
        f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=2 ",
        f"{P}BLOCK_START BlockType=TRIGGER Entity=GameEntity EffectCardId=x",
        # After the first action: combat has begun, the snapshot must not move.
        f"{P}TAG_CHANGE Entity={ref(20, 'FAKE_1', 'Fake One', 7)} tag=ATK value=99 ",
        f"{P}BLOCK_START BlockType=ATTACK Entity=GameEntity EffectCardId=x",
        f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=1 ",
        # Second combat: opponent's board emptied first, so it is left out.
        f"{P}TAG_CHANGE Entity={ref(30, 'FAKE_3', 'Fake Three', 15)} tag=ZONE value=GRAVEYARD ",
        f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=2 ",
        f"{P}BLOCK_START BlockType=ATTACK Entity=GameEntity EffectCardId=x",
    ]) + "\n"


class LogCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.log = self.folder / "Power.log"
        self.log.write_text(fake_log())
        self.library = Library.load(self.folder / "library.json")


class ReadCombatsTests(LogCase):
    def test_reads_both_boards_at_combat_start(self):
        """Catches: wrong order, hand minions counted, damage ignored, late changes leaking in,
        shadow (PowerTaskList) lines read, empty-board combats kept."""
        combats, names = read_combats(self.log)
        self.assertEqual(len(combats), 1)
        you, opp = combats[0].you, combats[0].opponent
        self.assertEqual((you.tier, opp.tier), (3, 2))
        self.assertEqual([m.card_id for m in you.minions], ["FAKE_2", "FAKE_1"])
        self.assertEqual((you.minions[1].attack, you.minions[1].health), (6, 4))
        self.assertEqual(you.minions[1].keywords, [V.TAUNT])
        self.assertEqual(you.minions[1].tier, 2)
        self.assertEqual((opp.minions[0].attack, opp.minions[0].health), (2, 3))
        self.assertEqual(opp.minions[0].keywords, [V.RESILIENT])
        self.assertEqual((opp.minions[0].parts, you.minions[0].parts), ([5551, 5552], []))
        self.assertEqual(names["FAKE_1"], "Fake One")

    def test_snapshot_waits_for_board_built_inside_a_block(self):
        """Catches: snapshot taken at a block nested in the board's creation (one of two minions).
        The opponent's board is empty until a block builds it."""
        lines = fake_log().splitlines()
        start = lines.index(f"{P}BLOCK_START BlockType=TRIGGER Entity=GameEntity EffectCardId=x")
        built = [f"{P}TAG_CHANGE Entity={ref(30, 'FAKE_3', 'Fake Three', 15)} tag=ZONE value=GRAVEYARD ",
                 f"{P}BLOCK_START BlockType=TRIGGER Entity=GameEntity EffectCardId=build",
                 *[f"{P}    " + line[len(P):] for line in entity(31, "FAKE_4", CONTROLLER=15, CARDTYPE="MINION",
                                                             ZONE="PLAY", ZONE_POSITION=2, ATK=1, HEALTH=1)],
                 f"{P}        BLOCK_START BlockType=TRIGGER Entity=31 EffectCardId=x",
                 *[f"{P}    " + line[len(P):] for line in entity(32, "FAKE_5", CONTROLLER=15, CARDTYPE="MINION",
                                                             ZONE="PLAY", ZONE_POSITION=3, ATK=1, HEALTH=1)],
                 f"{P}BLOCK_END"]
        self.log.write_text("\n".join(lines[:start] + built + lines[start:]) + "\n")
        opp = read_combats(self.log)[0][0].opponent
        self.assertEqual([m.card_id for m in opp.minions], ["FAKE_4", "FAKE_5"])

    def test_reads_hand_player_cards_and_attachments(self):
        """Catches: hand/other-zone minions mixed up, player cards or counters lost,
        attachments not grouped, removed or counter-less enchantments kept."""
        you, opp = read_combats(self.log)[0][0].you, read_combats(self.log)[0][0].opponent
        self.assertEqual([m.card_id for m in you.hand], ["FAKE_9"])
        self.assertEqual((you.hero_health, you.hero_armor, you.hero_damage), (22, 4, 12))
        self.assertEqual(you.player_cards, [
            {"card": "FAKE_POWER", "kind": "hero_power", "values": [3, 0]},
            {"card": "FAKE_TRINKET", "kind": "trinket", "values": []},
            {"card": "FAKE_SPELL", "kind": "spell", "values": []},
            {"card": "FAKE_GROWTH", "kind": "player_enchantment", "values": [39, 0]}])
        self.assertEqual(opp.player_cards, [{"card": "FAKE_RULE", "kind": "hidden_rule",
                                             "values": [3, 5, 7], "variant": 902}])
        self.assertEqual(you.minions[1].attached, [{"card": "FAKE_BUFF", "count": 2, "values": [2, 1]}])
        self.assertEqual(you.minions[0].attached, [{"card": "FAKE_MARK", "count": 1, "values": []}])

    def test_other_game_modes_ignored(self):
        """Catches: importing boards from a non-Battlegrounds game."""
        self.log.write_text(fake_log("GT_RANKED"))
        self.assertEqual(read_combats(self.log)[0], [])

    def test_missing_file_is_a_data_error(self):
        with self.assertRaisesRegex(DataError, "Could not read"):
            read_combats(self.folder / "nope.log")


class ImporterTests(LogCase):
    def setUp(self):
        super().setUp()
        self.combat = read_combats(self.log)[0][0]

    def map_all(self):
        for card, name in [("FAKE_1", "One"), ("FAKE_2", "Two"), ("FAKE_3", "Three"), ("FAKE_9", "Nine")]:
            self.library.put_minion(mk(name, 1, 1, keywords=[V.CLEAVE] if name == "One" else []))
            self.library.card_ids[card] = name

    def test_unmatched_cards_block_import(self):
        """Catches: importing a board with a card nobody matched to a minion."""
        self.assertEqual(unmapped_cards([self.combat.you], self.library), ["FAKE_1", "FAKE_2", "FAKE_9"])
        with self.assertRaisesRegex(DataError, "not matched"):
            to_warband(self.combat.you, "x", self.library)

    def test_import_saves_two_warbands_with_logged_stats(self):
        """Catches: slots losing the log's stats/keywords, or dropping keywords the log can't show."""
        self.map_all()
        names = import_combat(self.combat, self.library, "Round")
        self.assertEqual(names, ["Round (you)", "Round (opponent)"])
        again = Library.load(self.library.path)
        you = again.warbands["Round (you)"]
        self.assertEqual(you.tier, 3)
        self.assertEqual([s.minion for s in you.slots], ["Two", "One"])
        self.assertEqual((you.slots[1].attack, you.slots[1].health), (6, 4))
        self.assertEqual(you.slots[1].keywords, [V.TAUNT, V.CLEAVE])
        self.assertEqual(again.card_ids["FAKE_3"], "Three")
        self.assertEqual([s.minion for s in you.hand], ["Nine"])
        self.assertEqual(you.slots[1].attached,
                         [{"card": "FAKE_BUFF", "name": "FAKE_BUFF", "count": 2, "values": [2, 1]}])
        self.assertEqual([e["card"] for e in you.extras], ["FAKE_POWER", "FAKE_TRINKET", "FAKE_SPELL", "FAKE_GROWTH"])
        self.assertEqual(you.extras[0]["kind"], "hero_power")
        import_combat(self.combat, self.library, "Round")  # same name again replaces
        self.assertEqual(len(self.library.warbands), 2)

    def test_minion_from_log(self):
        """Catches: a created minion not matched, or overwriting a same-named minion."""
        self.library.put_minion(mk("Fake One", 9, 9))
        logged = self.combat.you.minions[1]
        made = minion_from_log(logged, "Fake One", self.library)
        self.assertEqual(made.name, "Fake One (FAKE_1)")
        self.assertEqual((made.tier, made.attack, made.health, made.keywords), (2, 6, 4, [V.TAUNT]))
        self.assertEqual(self.library.minions["Fake One"].attack, 9)
        self.assertEqual(self.library.card_ids["FAKE_1"], "Fake One (FAKE_1)")


class SlotKeywordTests(unittest.TestCase):
    def test_slot_keywords_replace_the_minions(self):
        """Catches: a fighter ignoring the slot's keywords (the imported ones)."""
        minions = {"Wall": mk("Wall", 1, 5, keywords=[V.TAUNT])}
        battle = Battle(minions, Warband("A", 1, [Slot("Wall", keywords=[])]),
                        Warband("B", 1, [Slot("Wall")]))
        self.assertEqual(battle.sides[0].fighters[0].keywords, set())
        self.assertEqual(battle.sides[1].fighters[0].keywords, {V.TAUNT})

    def test_unknown_slot_keyword_refused(self):
        library = Library(Path(tempfile.gettempdir()) / "unused.json")
        library.put_minion(mk("Wall", 1, 5))
        with self.assertRaisesRegex(DataError, "Unknown keyword"):
            library.put_warband(Warband("A", 1, [Slot("Wall", keywords=["sparkly"])]))


class LibraryCardIdTests(LogCase):
    def test_rename_follows_and_delete_forgets(self):
        """Catches: a card id left pointing at a renamed or deleted minion."""
        self.library.put_minion(mk("Old", 1, 1))
        self.library.card_ids["FAKE_1"] = "Old"
        self.library.put_minion(mk("New", 1, 1), old_name="Old")
        self.assertEqual(self.library.card_ids["FAKE_1"], "New")
        self.library.delete_minion("New")
        self.assertNotIn("FAKE_1", self.library.card_ids)


class FindLogsTests(unittest.TestCase):
    def test_newest_first(self):
        with tempfile.TemporaryDirectory() as folder:
            older, newer = Path(folder, "s1", "Power.log"), Path(folder, "s2", "Power.log")
            for path, stamp in [(older, 1000), (newer, 2000)]:
                path.parent.mkdir()
                path.write_text("")
                os.utime(path, (stamp, stamp))
            self.assertEqual(find_logs([folder, Path(folder, "missing")]), [newer, older])

    def test_named_game_log_folder_replaces_guesses_and_no_file_falls_back(self):
        from unittest import mock
        from autobattle import importer
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "log_folder.local.txt"
            guesses = {platform.system(): [Path("/guess")]}
            with mock.patch.object(importer, "LOG_FOLDER_FILE", file), \
                    mock.patch.object(importer, "LOG_FOLDERS", guesses):
                self.assertEqual(importer.game_log_folders(), [Path("/guess")])   # no file
                file.write_text("\n")
                self.assertEqual(importer.game_log_folders(), [Path("/guess")])   # empty file
                file.write_text(f"{folder}/D\n\n {folder}/E \n")
                self.assertEqual(importer.game_log_folders(),
                                 [Path(folder, "D"), Path(folder, "E")])
                log = Path(folder, "D", "s1", "Power.log")
                log.parent.mkdir(parents=True)
                log.write_text("")
                self.assertEqual(find_logs(), [log])   # find_logs() reads the setting



class CardFileTests(LogCase):
    def write_cards(self, cards):
        path = self.folder / "cards.json"
        path.write_text(json.dumps(cards))
        return load_cards(path)

    def test_load(self):
        """Catches: fields read wrong, or a missing/broken file handled badly."""
        cards = self.write_cards(FAKE_CARDS)
        self.assertEqual(len(cards), 11)
        self.assertEqual((cards["FAKE_1"].tier, cards["FAKE_1"].attack), (2, 2))
        self.assertTrue(cards["FAKE_1_G"].golden)
        self.assertEqual(load_cards(self.folder / "missing.json"), {})
        (self.folder / "bad.json").write_text("{not json")
        with self.assertRaisesRegex(DataError, "Download it again"):
            load_cards(self.folder / "bad.json")

    def test_minion_from_card(self):
        """Catches: wrong stats/types/keywords, golden copies clashing with the normal one,
        missing types not added, all-types cards not getting every type."""
        cards = self.write_cards(FAKE_CARDS)
        one = minion_from_card(cards["FAKE_1"], self.library)
        gold = minion_from_card(cards["FAKE_1_G"], self.library)
        both = minion_from_card(cards["FAKE_2"], self.library)
        self.assertEqual((one.name, one.attack, one.types, one.keywords), ("Card One", 2, ["Mech"], [V.TAUNT]))
        self.assertEqual(gold.name, "Card One (golden)")
        self.assertIn("Murloc", self.library.types)
        self.assertEqual(len(both.types), 11)
        self.assertEqual(self.library.card_ids["FAKE_1_G"], "Card One (golden)")
        # Only cards the shop offers are in the pool (not golden copies or tokens).
        self.assertEqual((one.pool, gold.pool, both.pool), (True, False, False))

    def test_auto_match_only_minions_in_the_file(self):
        """Catches: auto-match overwriting existing matches or inventing unknown cards."""
        cards = self.write_cards(FAKE_CARDS)
        self.library.put_minion(mk("Mine", 1, 1))
        self.library.card_ids["FAKE_2"] = "Mine"
        combat = read_combats(self.log)[0][0]
        made = auto_match([combat.you, combat.opponent], self.library, cards)
        self.assertEqual(sorted(made), ["Card Charm", "Card One", "Card Power", "Card Rule: Card God", "Card Three"])
        self.assertEqual(self.library.player_cards["Card Charm"].kind, V.ATTACHED)
        self.assertEqual(self.library.player_cards["Card Power"].kind, V.HERO_POWER)
        self.assertNotIn("FAKE_TRINKET", self.library.player_card_ids)  # no rules text: bookkeeping
        self.assertEqual(self.library.card_ids["FAKE_2"], "Mine")
        self.assertEqual(unmapped_cards([combat.you], self.library), ["FAKE_9"])
        self.library.put_minion(mk("Nine", 1, 1))
        self.library.card_ids["FAKE_9"] = "Nine"
        extras = to_warband(combat.you, "W", self.library).extras
        self.assertEqual([e.get("player_card") for e in extras], ["Card Power", None, None, None])
        band = to_warband(combat.you, "W", self.library)
        self.assertEqual((band.hero_health, band.hero_damage), (18, 12))  # armor is not health
        self.assertEqual(Warband.from_dict(band.to_dict()).hero_damage, 12)
        slots = to_warband(combat.you, "W", self.library).slots
        self.assertEqual(slots[1].attached[0]["player_card"], "Card Charm")
        self.assertIn("Card One", Library.load(self.library.path).minions)


class HandAndExtrasTests(unittest.TestCase):
    def setUp(self):
        self.library = Library(Path(tempfile.gettempdir()) / "unused.json")
        self.library.put_minion(mk("Held", 1, 1))

    def test_hand_counts_as_a_use(self):
        """Catches: renames missing hand slots, or deleting a minion still in a hand."""
        self.library.put_warband(Warband("W", 1, hand=[Slot("Held")]))
        self.library.put_minion(mk("Kept", 1, 1), old_name="Held")
        self.assertEqual(self.library.warbands["W"].hand[0].minion, "Kept")
        with self.assertRaisesRegex(DataError, "still used by"):
            self.library.delete_minion("Kept")
        with self.assertRaisesRegex(DataError, "not in the library"):
            self.library.put_warband(Warband("X", 1, hand=[Slot("Nobody")]))

    def test_limits_and_shapes(self):
        """Catches: oversized hands or malformed imported entries accepted."""
        with self.assertRaisesRegex(DataError, "hand holds at most"):
            self.library.put_warband(Warband("W", 1, hand=[Slot("Held")] * (V.HAND_SIZE + 1)))
        with self.assertRaisesRegex(DataError, "needs card, kind, values"):
            self.library.put_warband(Warband("W", 1, extras=[{"card": "X"}]))
        with self.assertRaisesRegex(DataError, "whole numbers"):
            self.library.put_warband(Warband("W", 1, [Slot("Held", attached=[
                {"card": "X", "count": 1, "values": ["3"]}])]))

    def test_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as folder:
            library = Library(Path(folder) / "library.json")
            library.put_minion(mk("Held", 1, 1))
            library.put_warband(Warband("W", 1, hand=[Slot("Held", 2, 2)],
                                        extras=[{"card": "X", "name": "X", "kind": "trinket",
                                                 "values": []}]))
            library.save()
            again = Library.load(library.path).warbands["W"]
            self.assertEqual((again.hand[0].attack, again.extras[0]["kind"]), (2, "trinket"))


class PlayerCardLibraryTests(unittest.TestCase):
    def setUp(self):
        from autobattle.models import PlayerCard
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.library = Library(Path(folder.name) / "library.json")
        self.library.put_minion(mk("Tok", 1, 1))
        self.card = PlayerCard("Pow", V.HERO_POWER, [{"trigger": V.START_OF_COMBAT, "action": V.SUMMON,
                                                      "minion": "Tok", "count": 1}])
        self.library.put_player_card(self.card)
        self.library.player_card_ids["GAME_POW"] = "Pow"
        self.library.put_warband(Warband("W", 1, extras=[{"card": "GAME_POW", "kind": V.HERO_POWER,
                                                          "values": [], "player_card": "Pow"}]))

    def test_saved_and_loaded(self):
        self.library.save()
        again = Library.load(self.library.path)
        self.assertEqual((again.player_cards["Pow"].effects, again.player_card_ids),
                         (self.card.effects, {"GAME_POW": "Pow"}))

    def test_renames_follow_and_deletes_are_guarded(self):
        """Catches: renames leaving warbands, card ids or summons pointing at old names;
        deleting a card or minion still in use."""
        from autobattle.models import PlayerCard
        self.library.put_player_card(PlayerCard("Power", V.HERO_POWER, self.card.effects), old_name="Pow")
        self.assertEqual(self.library.warbands["W"].extras[0]["player_card"], "Power")
        self.assertEqual(self.library.player_card_ids["GAME_POW"], "Power")
        self.library.put_minion(mk("Token", 1, 1), old_name="Tok")
        self.assertEqual(self.library.player_cards["Power"].effects[0]["minion"], "Token")
        with self.assertRaisesRegex(DataError, "player card 'Power'"):
            self.library.delete_minion("Token")
        with self.assertRaisesRegex(DataError, "still used by"):
            self.library.delete_player_card("Power")
        self.library.delete_warband("W")
        self.library.delete_player_card("Power")
        self.assertEqual(self.library.player_card_ids, {})

    def test_warband_link_must_exist(self):
        with self.assertRaisesRegex(DataError, "player card 'Nope'"):
            self.library.put_warband(Warband("X", 1, extras=[{"card": "", "kind": V.TRINKET,
                                                              "values": [], "player_card": "Nope"}]))

    def test_old_files_kind_labels_still_load(self):
        """Catches: libraries saved with the earlier screen-label kinds failing to load."""
        w = Warband.from_dict({"name": "Old", "tier": 1, "extras": [{"card": "X", "kind": "Hero power",
                                                                      "values": []}]})
        self.assertEqual(w.extras[0]["kind"], V.HERO_POWER)



class AttachedLibraryTests(unittest.TestCase):
    def test_links_in_attached_cards_are_kept_consistent(self):
        """Catches: renames or deletes missing player cards linked from attached cards."""
        from autobattle.models import PlayerCard
        library = Library(Path(tempfile.gettempdir()) / "unused.json")
        library.put_minion(mk("Host", 1, 1))
        library.put_player_card(PlayerCard("Charm", V.ATTACHED))
        entry = {"card": "X", "count": 1, "values": [], "player_card": "Charm"}
        library.put_warband(Warband("W", 1, [Slot("Host", attached=[entry])]))
        library.put_player_card(PlayerCard("Charm2", V.ATTACHED), old_name="Charm")
        self.assertEqual(library.warbands["W"].slots[0].attached[0]["player_card"], "Charm2")
        with self.assertRaisesRegex(DataError, "still used by"):
            library.delete_player_card("Charm2")
        bad = {"card": "X", "count": 1, "values": [], "player_card": "Nope"}
        with self.assertRaisesRegex(DataError, "player card 'Nope'"):
            library.put_warband(Warband("V", 1, [Slot("Host", attached=[bad])]))

    def test_only_combat_text_counts(self):
        """Catches: a library card made for every stat buff attached to a minion."""
        from autobattle.card_file import CardInfo, acts_in_combat
        info = lambda text: CardInfo("X", "X", "ENCHANTMENT", 1, 0, 1, [], [], text, False)
        self.assertTrue(acts_in_combat(info("<b>Start of Combat:</b> do it.")))
        self.assertFalse(acts_in_combat(info("+2/+1.")))
        self.assertFalse(acts_in_combat(info("<b>Reborn</b>")))



def card(card_id, name="C", tier=1, attack=1, health=1, text="", bg=True, **extra):
    raw = {"id": card_id, "name": name, "type": "MINION", "attack": attack, "health": health,
           "text": text, **extra}
    if bg:
        raw["techLevel"] = tier
    return raw


class VersionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_combat_and_warbands_carry_the_build(self):
        """Catches: the build number not read from the log, or lost on import or save."""
        path = self.folder / "Power.log"
        path.write_text(fake_log())
        combat = read_combats(path)[0][0]
        self.assertEqual(combat.build, 4242)
        library = Library(self.folder / "library.json")
        for card_id in ("FAKE_1", "FAKE_2", "FAKE_3", "FAKE_4", "FAKE_5", "FAKE_9"):
            library.put_minion(mk(card_id, 1, 1))
            library.card_ids[card_id] = card_id
        you, _ = import_combat(combat, library, "G")
        self.assertEqual(Library.load(library.path).warbands[you].build, 4242)

    def test_hand_made_warbands_keep_their_file_shape(self):
        self.assertNotIn("build", Warband("W").to_dict())
        with self.assertRaisesRegex(DataError, "game build"):
            validate_warband(Warband("W", build=0))

    def test_download_saves_only_a_real_card_file(self):
        """Catches: a broken download replacing or creating a card file."""
        from autobattle.card_file import build_path, download_build, saved_builds
        asked = []
        good = json.dumps([card("FAKE_1")]).encode()
        download_build(7, self.folder, fetch=lambda url: asked.append(url) or good)
        self.assertIn("/7/", asked[0])
        self.assertEqual(saved_builds(self.folder), [7])
        for bad in (b"<html>", json.dumps({"id": 1}).encode(), b"[]", b"[1, 2]"):
            with self.assertRaisesRegex(DataError, "build 8"):
                download_build(8, self.folder, fetch=lambda url: bad)
        def offline(url):
            raise OSError("no network")
        with self.assertRaisesRegex(DataError, "no network"):
            download_build(7, self.folder, fetch=offline)
        (self.folder / "9.part").write_text("half a download")
        self.assertEqual(saved_builds(self.folder), [7])
        self.assertEqual(build_path(7, self.folder).read_bytes(), good)

    def test_compare_lists_each_kind_of_change(self):
        """Catches: a changed stat, tier, text or type missed, or unchanged cards listed."""
        from autobattle.card_file import _info, compare_cards
        old = {c["id"]: _info(c) for c in [
            card("FAKE_1", "One", attack=2), card("FAKE_2", "Two", text="<b>Taunt</b>"),
            card("FAKE_3", "Same"), card("FAKE_4", "Gone"), card("FAKE_6", "Typed", races=["BEAST"]),
            card("FAKE_7", "Shop", bg=False, attack=1)]}
        new = {c["id"]: _info(c) for c in [
            card("FAKE_1", "One", attack=3, tier=2), card("FAKE_2", "Two", text="Taunt. Reborn"),
            card("FAKE_3", "Same"), card("FAKE_5", "Fresh"), card("FAKE_6", "Typed", races=["MURLOC"]),
            card("FAKE_7", "Shop", bg=False, attack=9)]}
        found = {c.name: c.changes for c in compare_cards(old, new)}
        self.assertEqual(found, {
            "One": ["tier: 1 -> 2", "attack: 2 -> 3"],
            "Two": ["text: Taunt -> Taunt. Reborn"],
            "Gone": ["gone in this version"], "Fresh": ["new in this version"],
            "Typed": ["types: BEAST -> MURLOC"]})
        self.assertEqual([c.name for c in compare_cards(old, new, only={"FAKE_1"})], ["One"])
        self.assertEqual(compare_cards(old, new, only=set()), [])  # an empty library matches nothing



class GemImportTests(unittest.TestCase):
    def test_gem_bonus_read_for_each_side_and_saved(self):
        """Catches: gem bonuses missed, given to the wrong side, or lost on import or save."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "Power.log"
        path.write_text(fake_log())
        combat = read_combats(path)[0][0]
        self.assertEqual((combat.you.gems, combat.opponent.gems), ([2, 3], [4, 0]))
        library = Library(Path(folder.name) / "library.json")
        for card_id in ("FAKE_1", "FAKE_2", "FAKE_3", "FAKE_9"):
            library.put_minion(mk(card_id, 1, 1))
            library.card_ids[card_id] = card_id
        you, them = import_combat(combat, library, "G")
        saved = Library.load(library.path)
        self.assertEqual((saved.warbands[you].gems, saved.warbands[them].gems), ([2, 3], [4, 0]))
        # The tavern spell bonus comes the same way (yours only here).
        self.assertEqual((combat.you.spell_bonus, combat.opponent.spell_bonus), ([2, 1], [0, 0]))
        self.assertEqual((saved.warbands[you].spell_bonus, saved.warbands[them].spell_bonus), ([2, 1], None))
        battle = Battle(saved.minions, saved.warbands[you], saved.warbands[them])
        self.assertEqual((battle.sides[0].spell_attack, battle.sides[0].spell_health), (2, 1))

    def test_unknown_opponent_bonus_is_zero(self):
        """Catches: an opponent with no player on its hero getting an earlier opponent's bonus."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "Power.log"
        path.write_text("\n".join(l for l in fake_log().splitlines() if "FakeOther" not in l))
        self.assertEqual(read_combats(path)[0][0].opponent.gems, [0, 0])

    def test_no_gem_bonus_leaves_the_field_out(self):
        side = LoggedSide(tier=1, hero_card="")
        self.assertEqual(side.gems, [0, 0])
        self.assertNotIn("gems", Warband("W").to_dict())
        with self.assertRaisesRegex(DataError, "gem bonus"):
            validate_warband(Warband("W", gems=[1]))
        with self.assertRaisesRegex(DataError, "(?i)tavern spell bonus"):
            validate_warband(Warband("W", spell_bonus=[1, -1]))



class CatalogTests(unittest.TestCase):
    """The effect catalog, with made-up card ids only."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        card_file = self.folder / "cards.json"
        card_file.write_text(json.dumps(FAKE_CARDS))
        self.cards = load_cards(card_file)
        self.library = Library(self.folder / "library.json")

    def catalog(self, cards):
        from autobattle.card_effects import load_catalog
        path = self.folder / "card_effects.json"
        path.write_text(json.dumps({"cards": cards}))
        return load_catalog(path)

    def test_copied_deathrattle_resolved_by_card_number(self):
        """Catches: the copied card not found by its number, its minion not
        made, the wrong value read, or the name not reaching the warband."""
        from autobattle.card_effects import apply_catalog, resolve_copies
        from autobattle.game_log import LoggedMinion, LoggedSide
        from autobattle.importer import to_warband
        catalog = self.catalog({
            "FAKE_MARK": {"effects": [], "copies_deathrattle_of": 2},
            "FAKE_GOD": [{"trigger": V.DEATHRATTLE, "action": V.DAMAGE, "target": V.ALL_ENEMIES, "amount": 1}]})
        carrier = LoggedMinion("FAKE_2", 1, 1, [], 1, attached=[
            {"card": "FAKE_MARK", "count": 1, "values": [901, 902]},   # value 1 is another card (a spell): read value 2
            {"card": "FAKE_MARK", "count": 1, "values": [77, 12345]}])  # unknown number: left alone
        side = LoggedSide(tier=1, hero_card="", minions=[carrier])
        minion_from_card(self.cards["FAKE_2"], self.library)
        self.assertEqual(resolve_copies([side], self.library, self.cards, catalog), 1)
        apply_catalog(self.library, self.cards, catalog)
        warband = to_warband(side, "W", self.library)
        self.assertEqual([e.get("copies") for e in warband.slots[0].attached], ["Card God", None])
        with self.assertRaisesRegex(DataError, "effect catalog"):
            self.catalog({"FAKE_MARK": {"effects": [], "copies_deathrattle_of": 4}})

    def test_pool_and_combined_parts_from_the_card_file(self):
        """Catches: shop-pool minions missing from random picks, tokens or
        golden copies added to the pool, or catalog parts not turned into
        library names."""
        from autobattle.card_effects import add_pool, apply_catalog
        self.assertEqual(add_pool(self.library, self.cards), ["Card One"])  # the one pool minion
        self.assertEqual(add_pool(self.library, self.cards), [])
        minion_from_card(self.cards["FAKE_2"], self.library)
        catalog = self.catalog({"FAKE_2": [{"trigger": V.DEATHRATTLE, "action": V.SUMMON_COMBINED, "count": 1,
                                            "parts_cards": ["FAKE_1", "FAKE_3"]}]})
        apply_catalog(self.library, self.cards, catalog)
        self.assertEqual(self.library.minions["Card Two"].effects[0]["parts"], ["Card One", "Card Three"])

    def test_minion_made_of_two_parts_imports_as_their_combination(self):
        """Catches: the part numbers not read, the wrong part naming the
        minion, the parts' stats/effects not combined, or the warband still
        using the plain card (which comes back from reborn too weak)."""
        from autobattle.card_effects import build_creations
        from autobattle.game_log import LoggedMinion, LoggedSide
        from autobattle.importer import to_warband
        catalog = self.catalog({"FAKE_GOD": [{"trigger": V.DEATHRATTLE, "action": V.DAMAGE,
                                              "target": V.ALL_ENEMIES, "amount": 1}]})
        minion_from_card(self.cards["FAKE_3"], self.library)
        made = LoggedMinion("FAKE_3", 3, 2, [], 1, parts=[902, 903])  # 903: not a card -> left as is
        plain = LoggedMinion("FAKE_3", 3, 2, [], 1, parts=[])
        side = LoggedSide(tier=1, hero_card="", minions=[made, plain])
        self.assertEqual(build_creations([side], self.library, self.cards, catalog), 0)
        made.parts = [902, 0]
        self.assertEqual(build_creations([side], self.library, self.cards, catalog), 0)
        self.cards["FAKE_3"] = replace(self.cards["FAKE_3"], dbf_id=903)
        self.assertEqual(build_creations([side], self.library, self.cards, catalog), 0)  # parts still [902, 0]
        made.parts = [902, 903]
        self.assertEqual(build_creations([side], self.library, self.cards, catalog), 1)
        combo = self.library.minions["Card Three + Card God"]
        self.assertEqual((combo.attack, combo.health), (3, 3))  # 2/2 + 1/1
        self.assertEqual([e["action"] for e in combo.effects], [V.DAMAGE])
        warband = to_warband(side, "W", self.library)
        self.assertEqual([s.minion for s in warband.slots], ["Card Three + Card God", "Card Three"])

    def test_missing_or_broken_catalog(self):
        from autobattle.card_effects import load_catalog
        self.assertEqual(load_catalog(self.folder / "none.json"), {})
        for text in ("not json", '{"wrong": 1}', '{"cards": {"FAKE_1": "not a list"}}'):
            (self.folder / "bad.json").write_text(text)
            with self.assertRaisesRegex(DataError, "effect catalog"):
                load_catalog(self.folder / "bad.json")

    def test_effects_fill_empty_cards_and_create_summoned_minions(self):
        """Catches: catalog effects not applied, a summoned card not created or not named,
        or a player card left out."""
        from autobattle.card_effects import apply_catalog
        minion_from_card(self.cards["FAKE_1"], self.library)
        from autobattle.card_file import player_card_from_card
        player_card_from_card(self.cards["FAKE_POWER"], V.HERO_POWER, self.library)
        self.library.card_ids["FAKE_3"] = "Deleted since"  # a stale match must not be used
        catalog = self.catalog({
            "FAKE_1": [{"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion_card": "FAKE_3", "count": 2}],
            "FAKE_POWER": [{"trigger": V.START_OF_COMBAT, "action": V.BUFF, "target": V.ALL_FRIENDS,
                            "attack": 1, "health": 1}],
            "FAKE_2": [{"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion_card": "FAKE_3", "count": 1}]})
        filled = apply_catalog(self.library, self.cards, catalog)
        self.assertEqual(sorted(filled), ["Card One", "Card Power"])  # FAKE_2 is not in the library
        self.assertEqual(self.library.minions["Card One"].effects[0]["minion"], "Card Three")
        self.assertEqual(self.library.card_ids["FAKE_3"], "Card Three")
        self.assertEqual(len(self.library.player_cards["Card Power"].effects), 1)
        self.assertEqual(apply_catalog(self.library, self.cards, catalog), [])  # already filled

    def test_a_given_effect_may_summon_a_card(self):
        """Catches: a card id inside a given effect left unresolved (the save then fails)."""
        from autobattle.card_effects import apply_catalog
        minion_from_card(self.cards["FAKE_1"], self.library)
        catalog = self.catalog({"FAKE_1": [{"trigger": V.DEATHRATTLE, "action": V.GRANT,
                                            "target": V.RANDOM_OTHER_FRIEND,
                                            "effect": {"trigger": V.DEATHRATTLE, "action": V.SUMMON,
                                                       "minion_card": "FAKE_3", "count": 1}}]})
        apply_catalog(self.library, self.cards, catalog)
        self.assertEqual(self.library.minions["Card One"].effects[0]["effect"]["minion"], "Card Three")

    def test_your_own_effects_are_never_replaced(self):
        """Catches: the catalog overwriting effects the user wrote."""
        from autobattle.card_effects import apply_catalog
        mine = [{"trigger": V.DEATHRATTLE, "action": V.BUFF, "target": V.ALL_FRIENDS, "attack": 9, "health": 9}]
        self.library.put_minion(mk("Mine", 1, 1, effects=mine))
        self.library.card_ids["FAKE_1"] = "Mine"
        catalog = self.catalog({"FAKE_1": [{"trigger": V.DEATHRATTLE, "action": V.SUMMON,
                                            "minion_card": "FAKE_3", "count": 1}]})
        self.assertEqual(apply_catalog(self.library, self.cards, catalog), [])
        self.assertEqual(self.library.minions["Mine"].effects, mine)

    def test_bad_catalog_effects_name_the_card(self):
        """Catches: a broken catalog entry saved, or an error that does not say which card."""
        from autobattle.card_effects import apply_catalog
        minion_from_card(self.cards["FAKE_1"], self.library)
        for effects, message in (
                ([{"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion_card": "NOPE", "count": 1}], "NOPE"),
                ([{"trigger": "never", "action": V.SUMMON, "minion": "X", "count": 1}], "Unknown effect trigger")):
            with self.assertRaisesRegex(DataError, f"card FAKE_1: .*{message}|card FAKE_1.*{message}"):
                apply_catalog(self.library, self.cards, self.catalog({"FAKE_1": effects}))
            self.assertEqual(self.library.minions["Card One"].effects, [])



class CatalogKeywordTests(CatalogTests):
    def test_catalog_keywords_are_added_never_removed(self):
        """Catches: catalog keywords not reaching the minion, or the minion's own ones dropped."""
        from autobattle.card_effects import apply_catalog
        minion_from_card(self.cards["FAKE_1"], self.library)  # has taunt from the card file
        catalog = self.catalog({"FAKE_1": {"keywords": [V.CLEAVE]}})
        self.assertEqual(apply_catalog(self.library, self.cards, catalog), ["Card One"])
        self.assertEqual(self.library.minions["Card One"].keywords, [V.TAUNT, V.CLEAVE])
        self.assertEqual(apply_catalog(self.library, self.cards, catalog), [])

    def test_bad_keyword_entries(self):
        from autobattle.card_effects import apply_catalog
        from autobattle.card_file import player_card_from_card
        minion_from_card(self.cards["FAKE_1"], self.library)
        with self.assertRaisesRegex(DataError, "unknown keyword"):
            apply_catalog(self.library, self.cards, self.catalog({"FAKE_1": {"keywords": ["flying"]}}))
        player_card_from_card(self.cards["FAKE_POWER"], V.HERO_POWER, self.library)
        with self.assertRaisesRegex(DataError, "player card has no keywords"):
            apply_catalog(self.library, self.cards, self.catalog({"FAKE_POWER": {"keywords": [V.TAUNT]}}))
        for bad in ({"effects": "not a list"}, {"keywords": "taunt"}):
            with self.assertRaisesRegex(DataError, "effect catalog"):
                self.catalog({"FAKE_1": bad})



class VariantTests(LogCase):
    """A player card that varies by what it makes (e.g. which minion a rule wakes)."""

    def setUp(self):
        super().setUp()
        (self.folder / "cards.json").write_text(json.dumps(FAKE_CARDS))
        self.cards = load_cards(self.folder / "cards.json")
        self.combat = read_combats(self.log)[0][0]

    def test_variant_gets_its_own_player_card(self):
        """Catches: every variant sharing one player card, a bad name, or the number kept in the warband."""
        from autobattle.importer import auto_match
        auto_match([self.combat.you, self.combat.opponent], self.library, self.cards)
        self.assertEqual(self.library.player_card_ids["FAKE_RULE/FAKE_GOD"], "Card Rule: Card God")
        self.assertNotIn("FAKE_RULE", self.library.player_card_ids)
        for card, name in [("FAKE_1", "One"), ("FAKE_2", "Two"), ("FAKE_9", "Nine")]:
            self.library.card_ids[card] = self.library.card_ids.get(card) or name
            if name not in self.library.minions and card not in ("FAKE_1", "FAKE_2"):
                self.library.put_minion(mk(name, 1, 1))
        import_combat(self.combat, self.library, "Round")
        extra = Library.load(self.library.path).warbands["Round (opponent)"].extras[0]
        self.assertEqual((extra["card"], extra["name"], extra["values"], extra.get("player_card")),
                         ("FAKE_RULE/FAKE_GOD", "Card Rule: Card God", [3, 5, 7], "Card Rule: Card God"))
        self.assertNotIn("variant", extra)
        auto_match([self.combat.you, self.combat.opponent], self.library, self.cards)  # twice: no change
        self.assertEqual(sorted(k for k in self.library.player_card_ids if "RULE" in k), ["FAKE_RULE/FAKE_GOD"])

    def test_without_the_made_card_the_plain_card_is_used(self):
        """Catches: a variant the card file lacks (or a card file lacking the rule) breaking the import."""
        from autobattle.importer import auto_match
        cards = {k: v for k, v in self.cards.items() if k != "FAKE_RULE"}
        auto_match([self.combat.opponent], self.library, cards)  # no crash, nothing made for the rule
        self.assertEqual(self.combat.opponent.player_cards[0]["card"], "FAKE_RULE")
        cards = {k: v for k, v in self.cards.items() if k != "FAKE_GOD"}
        auto_match([self.combat.opponent], self.library, cards)
        self.assertIn("FAKE_RULE", self.library.player_card_ids)

    def test_variant_number_never_reaches_a_warband(self):
        """Catches: the raw card number saved in a warband, with or without a card file."""
        from autobattle.importer import auto_match
        auto_match([self.combat.opponent], self.library, self.cards)
        self.assertNotIn("variant", self.combat.opponent.player_cards[0])
        combat = read_combats(self.log)[0][0]  # fresh, no card file used
        for card, name in [("FAKE_1", "One"), ("FAKE_2", "Two"), ("FAKE_9", "Nine")]:
            self.library.put_minion(mk(name, 1, 1))
            self.library.card_ids[card] = name
        import_combat(combat, self.library, "Plain")
        self.assertNotIn("variant", self.library.warbands["Plain (opponent)"].extras[0])

    def test_a_fight_set_up_again_keeps_its_variant(self):
        """Catches: the player card gone the second time the same fight is simulated or watched."""
        from autobattle.importer import auto_match
        for _ in range(2):   # each set-up starts from a library of its own
            library = Library(self.folder / "again.json")
            auto_match([self.combat.opponent], library, self.cards)
            self.assertIn("FAKE_RULE/FAKE_GOD", library.player_card_ids)

    def test_catalog_entry_for_variant_or_plain_card(self):
        """Catches: a variant ignoring its own catalog entry or the plain card's."""
        from autobattle.card_effects import apply_catalog
        from autobattle.card_file import player_card_from_card, variant_info
        player_card_from_card(variant_info("FAKE_RULE", "FAKE_GOD", self.cards), V.HIDDEN_RULE, self.library)
        own = [{"trigger": V.AVENGE, "avenge": 2, "action": V.SUMMON, "minion_card": "FAKE_GOD", "count": 1,
                "counters": {"attack": 2, "health": 3}, V.EXCEPT_SUMMONED: True}]
        plain = [{"trigger": V.START_OF_COMBAT, "action": V.BUFF, "target": V.ALL_FRIENDS, "attack": 1, "health": 1}]
        path = self.folder / "c.json"
        path.write_text(json.dumps({"cards": {"FAKE_RULE": plain}}))
        from autobattle.card_effects import load_catalog
        apply_catalog(self.library, self.cards, load_catalog(path))
        self.assertEqual(self.library.player_cards["Card Rule: Card God"].effects, plain)
        self.library.put_player_card(PlayerCard("Card Rule: Card God", V.HIDDEN_RULE), old_name="Card Rule: Card God")
        path.write_text(json.dumps({"cards": {"FAKE_RULE": plain, "FAKE_RULE/FAKE_GOD": own}}))
        apply_catalog(self.library, self.cards, load_catalog(path))
        effect = self.library.player_cards["Card Rule: Card God"].effects[0]
        self.assertEqual((effect["minion"], effect["counters"]), ("Card God", {"attack": 2, "health": 3}))



class WantedAttachmentTests(LogCase):
    def test_catalog_listed_attachment_is_created(self):
        """Catches: an attached card the catalog covers skipped because its text looks inactive."""
        from autobattle.importer import auto_match
        (self.folder / "cards.json").write_text(json.dumps(FAKE_CARDS))
        cards = load_cards(self.folder / "cards.json")
        combat = read_combats(self.log)[0][0]
        combat.you.minions[0].attached.append({"card": "FAKE_MARK", "count": 1, "values": []})
        auto_match([combat.you], self.library, cards)
        self.assertNotIn("FAKE_MARK", self.library.player_card_ids)
        auto_match([combat.you], self.library, cards, {"FAKE_MARK"})
        name = self.library.player_card_ids["FAKE_MARK"]
        self.assertEqual(self.library.player_cards[name].kind, V.ATTACHED)


if __name__ == "__main__":
    unittest.main()


class LiveTests(LogCase):
    """The window-free path a future overlay uses: follow a growing log, get odds."""

    def test_follower_returns_each_combat_once_as_the_log_grows(self):
        """Catches: re-reading old lines, losing a line cut between reads, or not
        starting over when the game starts a fresh log under the same name."""
        from autobattle.live import LogFollower
        text = fake_log().encode()
        cut = text.index(b"BOARD_VISUAL_STATE value=2") + 10  # mid-line, before combat starts
        self.log.write_bytes(text[:cut])
        follower = LogFollower(self.log)
        self.assertEqual(follower.poll(), [])
        with open(self.log, "ab") as log:
            log.write(text[cut:])
        first = follower.poll()
        self.assertEqual([(c.game, c.number) for c in first], [(1, 1)])
        self.assertEqual(first[0].you.minions, read_combats(self.log)[0][0].you.minions)
        self.assertEqual(follower.poll(), [])
        self.log.write_bytes(text[:100])  # shorter: a new session reusing the file
        follower.poll()
        self.log.write_bytes(text)
        self.assertEqual(len(follower.poll()), 1)
        self.assertEqual(LogFollower(self.folder / "not yet.log").poll(), [])

    def test_odds_for_a_logged_combat_without_a_window(self):
        """Catches: unmatched cards simulated silently, the stop hook ignored, or
        the warbands saved into the library by a read-only odds check."""
        from autobattle.live import odds
        path = self.folder / "cards.json"
        path.write_text(json.dumps(FAKE_CARDS))
        cards, combat = load_cards(path), read_combats(self.log)[0][0]
        with self.assertRaisesRegex(DataError, "FAKE_9"):
            odds(combat, self.library, cards, {}, runs=5)
        self.library.put_minion(mk("Nine", 1, 1))
        self.library.card_ids["FAKE_9"] = "Nine"
        stats = odds(combat, self.library, cards, {}, runs=20, seed=1)
        self.assertEqual((stats.runs, stats.wins_a + stats.wins_b + stats.ties), (20, 20))
        self.assertEqual(odds(combat, self.library, cards, {}, runs=20, stop=lambda: True).runs, 0)
        self.assertEqual(self.library.warbands, {})


def empty_log(mine, theirs, named=True, effect=(), end=()):
    """One solo fight where a side may have no minions, written in the game's order: the combat view, both boards
    named as fighting now, the opponent's board built inside that action, then the next outermost action."""
    hero = lambda i, card, player: entity(i, card, CONTROLLER=player, CARDTYPE="HERO", ZONE="PLAY",
                                          PLAYER_TECH_LEVEL=2, HEALTH=30)
    minion = lambda i, player: entity(i, "FAKE_1", CONTROLLER=player, CARDTYPE="MINION", ZONE="PLAY",
                                      ZONE_POSITION=i % 10 + 1, ATK=3, HEALTH=4, TECH_LEVEL=1)
    tag = lambda who, name, value: f"{P}    TAG_CHANGE Entity={who} tag={name} value={value} "
    return "\n".join([
        "D 00:00:00.0000000 GameState.DebugPrintGame() - GameType=GT_BATTLEGROUNDS", f"{P}CREATE_GAME",
        f"{P}    Player EntityID=2 PlayerID=7 GameAccountId=[hi=123 lo=4]",
        f"{P}    Player EntityID=3 PlayerID=15 GameAccountId=[hi=0 lo=0]",
        "D 00:00:00.0000000 GameState.DebugPrintGame() - PlayerID=7, PlayerName=FakeMe#1",
        *hero(10, "FAKE_HERO_A", 7), *(line for i in range(mine) for line in minion(20 + i, 7)),
        tag("GameEntity", "BOARD_VISUAL_STATE", 2),
        f"{P}BLOCK_START BlockType=TRIGGER Entity=FakeOther EffectCardId=x",   # before any board is named
        *([tag("FakeMe#1", "BACON_CURRENT_COMBAT_PLAYER_ID", 7)] if named else []),
        *([tag("FakeOther", "BACON_CURRENT_COMBAT_PLAYER_ID", 5)] if named else []),
        *hero(11, "FAKE_HERO_B", 15),
        f"{P}    BLOCK_START BlockType=TRIGGER Entity=GameEntity EffectCardId=x",   # inside the building action
        *(line for i in range(theirs) for line in minion(30 + i, 15)),
        f"{P}BLOCK_START BlockType=TRIGGER Entity=GameEntity EffectCardId=x", *effect,
        *([f"{P}BLOCK_START BlockType=ATTACK Entity={ref(*end)} EffectCardId=x"] if end else []),
    ] + [""])


OVER = f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value=1 \n"


class EmptyBoardTests(LogCase):
    """Fights where a side starts with no minions."""

    def read(self, text):
        self.log.write_text(text)
        return read_combats(self.log)[0]

    def test_the_odds_say_what_an_empty_board_means(self):
        """Catches: such a fight never read ("waiting for fight"), or its sides mixed up. The numbers come from
        the simulator: damage = 2 (tavern tier) + 2 (card tier) for each minion left."""
        from autobattle.live import odds
        path = self.folder / "cards.json"
        path.write_text(json.dumps(FAKE_CARDS))
        for mine, theirs, wins, ties, losses, damage in ((0, 2, 0, 0, 9, 6), (0, 0, 0, 9, 0, 0), (3, 0, 9, 0, 0, 8)):
            with self.subTest(mine=mine, theirs=theirs):
                combat, = self.read(empty_log(mine, theirs))
                self.assertEqual((len(combat.you.minions), len(combat.opponent.minions)), (mine, theirs))
                self.assertEqual((combat.you.hero_card, combat.opponent.hero_card), ("FAKE_HERO_A", "FAKE_HERO_B"))
                stats = odds(combat, self.library, load_cards(path), {}, runs=9, seed=1)
                self.assertEqual((stats.wins_a, stats.ties, stats.wins_b), (wins, ties, losses))
                self.assertEqual(dict(stats.outcomes), {("A" if wins else "B" if losses else None, damage): 9})

    def test_a_board_not_written_yet_is_never_taken_for_an_empty_one(self):
        """Catches: a sure loss or win shown because the log is still being written, was cut, or never named
        the boards; or the board taken inside the action that builds it."""
        text = empty_log(0, 2)
        self.assertEqual(self.read(empty_log(0, 2, named=False)), [])
        last = text.rindex(f"{P}BLOCK_START")
        self.assertEqual(self.read(text[:last]), [])
        for start in range(text.index(f"{P}CREATE_GAME") + 1, last, 400):   # a log that begins in the middle
            self.assertEqual(self.read(text[text.index("\n", start) + 1:]), [])

    def test_effects_at_the_start_of_the_fight_come_after_the_empty_board(self):
        """Catches: a minion made by a start-of-combat effect counted as part of the board (it would be made twice)."""
        made = entity(50, "FAKE_1", CONTROLLER=7, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1, ATK=1, HEALTH=1)
        block = f"{P}BLOCK_START BlockType=TRIGGER Entity=GameEntity EffectCardId=x"
        combat, = self.read(empty_log(0, 2, effect=[*made, block]))
        self.assertEqual(combat.you.minions, [])

    def test_the_turn_gets_its_boards_and_result(self):
        """Catches: a fight with two empty boards left without a result, or the opponent not named."""
        from autobattle.game_record import build_record, record_fights
        from autobattle.game_story import read_game
        cases = ((empty_log(0, 2, end=(11, "FAKE_HERO_B", "Fake B", 15)), "lost", 0, 2), (empty_log(0, 0), "tie", 0, 0),
                 (empty_log(2, 0, end=(10, "FAKE_HERO_A", "Fake A", 7)), "won", 2, 0))
        for text, result, mine, theirs in cases:
            reader = read_game((text + OVER).splitlines())
            turn = reader.stories[0].turns[0]
            self.assertEqual((turn.result, len(turn.warband), len(turn.opponent_warband), turn.combat_number),
                             (result, mine, theirs, 1))
            self.assertIn(turn.opponent, ("Fake B", "FAKE_HERO_B"))
            # The saved game, written and read back, gives the same fight and turn (what the replay windows use).
            fight, = record_fights(json.loads(json.dumps(build_record(reader, 1))))
            self.assertEqual((fight.combat, fight.turn), (reader.combats[0], turn))
        cut = read_game((empty_log(0, 2, named=False) + OVER).splitlines())
        self.assertEqual((cut.combats, [t.result for t in cut.stories[0].turns]), ([], []))

    def test_the_number_of_a_fight_stays_the_same(self):
        """Catches: fights after one with an empty board counted one too many or too few (saved games join on it)."""
        second = empty_log(2, 1)
        second = second[second.index(f"{P}    TAG_CHANGE Entity=GameEntity tag=BOARD"):]
        combats = self.read(empty_log(0, 0) + OVER
                            + "\n".join(entity(21, "FAKE_1", CONTROLLER=7, CARDTYPE="MINION", ZONE="PLAY", ATK=1,
                                               HEALTH=1)) + "\n" + second)
        self.assertEqual([(c.number, len(c.you.minions), len(c.opponent.minions)) for c in combats],
                         [(1, 0, 0), (2, 1, 1)])


class LogBaseStatsTests(LogCase):
    """A card the game changed : the log's base stats and tier for new copies."""

    def reader_with(self, *creations):
        reader = LogReader()
        for line in [f"{P}CREATE_GAME", *[l for c in creations for l in c], f"{P}TAG_CHANGE Entity=1 tag=X value=1 "]:
            reader.feed(line)
        return reader

    def test_only_new_copies_seen_twice_and_alike_count(self):
        """Catches: a buffed copy taken for the card's base stats (born on the board, copied from another
        minion, or one odd sighting among the rest), a single sighting trusted, or values kept across games."""
        new = dict(CARDTYPE="MINION", ZONE="SETASIDE", ATK=11, HEALTH=17, TECH_LEVEL=5)
        reader = self.reader_with(
            entity(1, "FAKE_3", **new), entity(2, "FAKE_3", **{**new, "ZONE": "HAND"}),
            entity(3, "FAKE_3", **{**new, "ZONE": "PLAY", "ATK": 40}),                 # summoned in a fight, buffed
            entity(4, "FAKE_3", **{**new, "ATK": 9, "COPIED_FROM_ENTITY_ID": 1}),       # a copy of a buffed one
            entity(5, "FAKE_1", **new), entity(6, "FAKE_1", **{**new, "ATK": 5}),       # two values: no answer
            entity(7, "FAKE_2", **new))                                                 # seen once: no answer
        self.assertEqual(reader.base_stats(), {"FAKE_3": [11, 17, 5]})
        reader.feed(f"{P}CREATE_GAME")
        self.assertEqual(reader.base_stats(), {})

    def test_each_combat_carries_the_damage_limit_of_its_start(self):
        """Catches: a limit missed in one of the three ways the game writes it, one raised during the fight
        used for that fight, a switched-off limit still used, or one kept for the next game."""
        cap, on = "tag=BACON_COMBAT_DAMAGE_CAP value={} ", "tag=BACON_COMBAT_DAMAGE_CAP_ENABLED value={} "
        named, numbered, block = (P + "TAG_CHANGE Entity=GameEntity ", P + "TAG_CHANGE Entity=7 ", P + "    ")
        lines = fake_log().splitlines()
        start = lines.index(f"{P}CREATE_GAME") + 1
        for where in (named, numbered, block):
            reader = LogReader()
            for line in lines[:start] + [where + cap.format(5), where + on.format(1)] + lines[start:]:
                reader.feed(line)
            reader.feed(named + cap.format(10))
            self.assertEqual((reader.combats[0].damage_cap, reader.damage_cap()), (5, 10))
            reader.feed(named + on.format(0))
            self.assertIsNone(reader.damage_cap())
            reader.feed(named + on.format(1))
            reader.feed(f"{P}CREATE_GAME")
            self.assertIsNone(reader.damage_cap())

    def test_combats_carry_the_log_values_and_the_fight_uses_them(self):
        """Catches: the combat snapshot without the values, the fight's templates or the saved minions
        changed in place, a reborn copy or the damage still using the card file's stats and tier, or no
        line for the problems list, or a hero power used before the turn its text says it unlocks."""
        reader = LogReader()
        shop = [l for i in (40, 41) for l in entity(i, "FAKE_3", CARDTYPE="MINION", ZONE="SETASIDE",
                                                     ATK=11, HEALTH=17, TECH_LEVEL=5)]
        lines = fake_log().splitlines()
        start = lines.index(f"{P}CREATE_GAME") + 3
        turn = [f"{P}    GameEntity EntityID=1", f"{P}        tag=TURN value=12 "]   # as after a reconnect
        for line in lines[:start] + turn + shop + lines[start:]:
            reader.feed(line)
        self.assertEqual(reader.combats[0].turn, 6)
        reader.feed(f"{P}TAG_CHANGE Entity=GameEntity tag=TURN value=13 ")   # the shop of turn 7
        self.assertEqual(reader.game_turn(), 7)
        ids = ("FAKE_1", "FAKE_2", "FAKE_3", "FAKE_9")
        power = CardInfo("FAKE_POWER", "Power", "HERO_POWER", 1, 0, 0, [], [], "Copy. <i>(Unlocks on Turn 7.)</i>", False)
        known = {i: CardInfo(i, i, "MINION", 1, 1, 1, [], [], "", False) for i in ids} | {power.card_id: power}
        for fought, there in ((6, False), (7, True), (None, True)):   # None: a fight whose turn isn't known
            fight = setup_fight(replace(read_combats(self.log)[0][0], turn=fought), known, {}, {})
            self.assertEqual("FAKE_POWER" in [e["card"] for e in fight.warband_a.extras], there, fought)
        self.assertEqual(reader.combats[0].base_stats.get("FAKE_3"), [11, 17, 5])
        cards = {c.card_id: c for c in [CardInfo("FAKE_3", "Card Three", "MINION", 2, 19, 29, [], [], "", False)]}
        saved = mk("Three", 19, 29, tier=2, keywords=[V.REBORN])
        minions = {"Three": saved, "Wall": mk("Wall", 9, 99)}
        patched_minions, notes = log_stats.patched(minions, {"FAKE_3": "Three"}, {"FAKE_3": [11, 17, 5]}, cards)
        self.assertEqual((saved.attack, saved.health, saved.tier), (19, 29, 2))   # the saved minion is untouched
        self.assertEqual(notes, ["Card Three (FAKE_3): the game log says 11/17 tier 5, the card file says "
                                 "19/29 tier 2; using the log"])
        fight = Battle(patched_minions, Warband("A", 1, [Slot("Three", attack=30, health=1)]),
                       Warband("B", 1, [Slot("Wall")]), rng=random.Random(0))
        side, enemy = fight.sides
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual((side.fighters[0].attack, side.fighters[0].health), (11, 1))   # reborn from the log's card
        self.assertEqual(side.fighters[0].template.tier, 5)
        self.assertEqual(log_stats.patched(minions, {"FAKE_3": "Three"}, {"FAKE_3": [19, 29, 2]}, cards)[1], [])
