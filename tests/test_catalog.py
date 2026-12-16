"""The card catalog as library minions (catalog_minions.py): made-up cards only."""

import json
import tempfile
import unittest
from pathlib import Path

from autobattle import vocabulary as V
from autobattle.card_effects import load_catalog, status_with_missing, usable_catalog
from autobattle.card_file import load_cards
from autobattle.catalog_minions import add_catalog_minions
from autobattle.combat import Battle
from autobattle.game_log import Combat, LoggedMinion, LoggedSide
from autobattle.library import Library
from autobattle.live import odds
from autobattle.live_odds import rough_cards
from autobattle.models import DataError, Slot, Warband
from tests.helpers import mk

CARDS = [
    {"id": "FAKE_A", "name": "Made Up Cat", "type": "MINION", "techLevel": 1, "attack": 2, "health": 3,
     "races": ["BEAST"]},
    {"id": "FAKE_A_G", "name": "Made Up Cat", "type": "MINION", "techLevel": 1, "attack": 4, "health": 6,
     "races": ["BEAST"], "battlegroundsNormalDbfId": 1},
    {"id": "FAKE_B1", "name": "Twin", "type": "MINION", "techLevel": 2, "attack": 1, "health": 1},
    {"id": "FAKE_B2", "name": "Twin", "type": "MINION", "techLevel": 3, "attack": 2, "health": 2},
    {"id": "FAKE_C", "name": "Mine", "type": "MINION", "techLevel": 1, "attack": 1, "health": 1},
    {"id": "FAKE_OLD_G", "name": "Lone", "type": "MINION", "techLevel": 1, "attack": 1, "health": 1},  # golden id, no flag
    {"id": "FAKE_SPELL", "name": "A Spell", "type": "SPELL", "techLevel": 1},
    {"id": "FAKE_NOT_BG", "name": "Other Game", "type": "MINION", "attack": 1, "health": 1},
]
DEATH = [{"trigger": V.DEATHRATTLE, "action": V.DAMAGE, "target": V.ALL_ENEMIES, "amount": 1}]


class CatalogCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "cards.json").write_text(json.dumps(CARDS))
        self.cards = load_cards(self.folder / "cards.json")
        self.library = Library(self.folder / "library.json")

    def effects(self, cards):
        path = self.folder / "card_effects.json"
        path.write_text(json.dumps({"cards": cards}))
        return load_catalog(path)


class CatalogMinionTests(CatalogCase):
    def add(self, effects=None):
        return add_catalog_minions(self.library, self.cards, self.effects(effects or {}))

    def test_every_battlegrounds_minion_is_listed_with_stable_names(self):
        """Catches: a card missing from the Minions list, two cards merged under one name,
        a custom minion overwritten, or names that depend on load order."""
        self.library.put_minion(mk("Mine", 9, 9))
        self.assertEqual(self.add(), [])
        self.assertEqual(sorted(self.library.catalog),
                         ["Lone (golden)", "Made Up Cat", "Made Up Cat (golden)", "Mine (FAKE_C)",
                          "Twin (FAKE_B1)", "Twin (FAKE_B2)"])
        self.assertEqual(self.library.minions["Mine"].attack, 9)   # the custom one is untouched
        self.assertEqual(self.library.card_ids["FAKE_A_G"], "Made Up Cat (golden)")
        self.assertEqual(self.library.catalog_golden, {"Made Up Cat (golden)", "Lone (golden)"})
        self.assertEqual((self.library.minions["Made Up Cat"].tier, self.library.minions["Made Up Cat"].types),
                         (1, ["Beast"]))

    def test_older_sets_copies_of_a_battlegrounds_card_are_marked_to_hide(self):
        """Catches (owner's screenshot): the Minions list showing an old set's copy next to the
        Battlegrounds card of the same name; or hiding a card that has no Battlegrounds-set twin."""
        cards = [dict(c, set="BATTLEGROUNDS") for c in CARDS]
        cards[3]["set"] = "OLD_SET"                                   # Twin FAKE_B2: an old copy of FAKE_B1
        cards.append({"id": "FAKE_SOLO", "name": "Only Old", "type": "MINION", "techLevel": 1, "set": "OLD_SET"})
        (self.folder / "cards.json").write_text(json.dumps(cards))
        add_catalog_minions(self.library, load_cards(self.folder / "cards.json"), self.effects({}))
        self.assertEqual(self.library.catalog_copies, {"Twin (FAKE_B2)"})
        self.assertIn("Only Old", self.library.catalog)

    def test_reprints_of_an_old_card_show_once(self):
        """Catches (owner's screenshot: two identical cards side by side): an old card and its reprint
        both shown when no Battlegrounds-set card has the name; the kept one must be the one the game links;
        two linked cards of one name are different cards and both stay."""
        cards = [{"id": "CORE_FAKE_R", "name": "Reprinted", "type": "MINION", "techLevel": 1, "set": "CORE"},
                 {"id": "FAKE_R", "name": "Reprinted", "type": "MINION", "techLevel": 1, "set": "OLD_SET",
                  "battlegroundsPremiumDbfId": 7},
                 {"id": "FAKE_S", "name": "Unlinked", "type": "MINION", "techLevel": 1, "set": "OLD_SET"},
                 {"id": "VAN_FAKE_S", "name": "Unlinked", "type": "MINION", "techLevel": 1, "set": "VANILLA"},
                 {"id": "FAKE_T1", "name": "Two Kinds", "type": "MINION", "techLevel": 2, "set": "OLD_SET",
                  "battlegroundsPremiumDbfId": 8},
                 {"id": "FAKE_T2", "name": "Two Kinds", "type": "MINION", "techLevel": 5, "set": "OLD_SET",
                  "battlegroundsPremiumDbfId": 9}]
        (self.folder / "cards.json").write_text(json.dumps(cards))
        add_catalog_minions(self.library, load_cards(self.folder / "cards.json"), self.effects({}))
        self.assertEqual(self.library.catalog_copies, {"Reprinted (CORE_FAKE_R)", "Unlinked (VAN_FAKE_S)"})

    def test_catalog_minions_get_their_effects_and_a_bad_entry_only_costs_its_own(self):
        """Catches: effects missing from catalog minions, or one broken catalog entry
        stopping the rest (and leaving unmarked minions that would be saved)."""
        bad = [{"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion_card": "FAKE_A", "count": 0}]
        problems = self.add({"FAKE_A": DEATH, "FAKE_B1": bad})
        self.assertEqual(self.library.minions["Made Up Cat"].effects, DEATH)
        self.assertEqual(self.library.minions["Twin (FAKE_B1)"].effects, [])
        self.assertEqual((len(problems), "FAKE_B1" in problems[0]), (1, True))
        self.assertEqual(len(self.library.catalog), 6)

    def test_never_saved_never_changed_but_copyable_and_usable(self):
        """Catches: the catalog written into the user's library file, a catalog minion edited
        or deleted, a copy not editable, or a catalog minion not usable in a warband and battle."""
        self.add({"FAKE_A": DEATH})
        self.library.put_minion(mk("Own", 1, 1))
        self.library.save()
        saved = json.loads(self.library.path.read_text())
        self.assertEqual(([m["name"] for m in saved["minions"]], saved["card_ids"]), (["Own"], {}))
        cat = self.library.minions["Made Up Cat"]
        with self.assertRaisesRegex(DataError, "Use Copy"):
            self.library.put_minion(cat, old_name="Made Up Cat")
        with self.assertRaisesRegex(DataError, "Use Copy"):
            self.library.delete_minion("Made Up Cat")
        import copy
        mine = copy.deepcopy(cat)
        mine.name = "My Cat"
        self.library.put_minion(mine)
        self.library.put_minion(mine, old_name="My Cat")
        self.assertNotIn("My Cat", self.library.catalog)
        left, right = Warband("L", 1, [Slot("Made Up Cat")]), Warband("R", 1, [Slot("My Cat")])
        self.library.put_warband(left)
        self.library.save()
        result = Battle(self.library.minions, left, right, keep_log=True).run()
        self.assertIn(result.winner, ("A", "B", None))
        reloaded = Library.load(self.library.path)
        add_catalog_minions(reloaded, self.cards, self.effects({}))   # the saved warband finds its minion again
        self.assertEqual(reloaded.minions[reloaded.warbands["L"].slots[0].minion].name, "Made Up Cat")


class NewerCardDataTests(CatalogCase):
    """Card data made for a newer app: what this one doesn't understand is said, never dropped in silence."""

    def test_an_unknown_effect_leaves_the_fight_running_and_the_card_marked_missing(self):
        """Catches: an unknown action stopping the whole fight, an unknown group quietly doing nothing
        (also inside another effect), or the card not named as missing."""
        bonus = {"trigger": V.DEATHRATTLE, "action": V.GAME_BUFF, "group": "minions of the future", "attack": 1, "health": 0}
        summon = {"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion_card": "FAKE_A", "count": 1}
        for effect in ({"trigger": V.DEATHRATTLE, "action": "action of the future"}, bonus, {**summon, V.OVERFLOW: bonus}):
            catalog, problems = usable_catalog(self.cards, self.effects({"FAKE_B1": [effect], "FAKE_C": DEATH}))
            self.assertEqual(list(problems), ["FAKE_B1"])
            self.assertEqual(catalog["FAKE_C"]["effects"], DEATH)
            sides = [LoggedSide(1, "", [LoggedMinion(card, 1, 1, [], 1)]) for card in ("FAKE_B1", "FAKE_C")]
            combat, status = Combat(1, 1, "t", *sides), status_with_missing({}, problems)
            self.assertEqual(rough_cards(combat, self.cards, catalog, status), ["Twin (missing)"])
            self.assertEqual(odds(combat, Library(self.folder / "new.json"), self.cards, catalog, runs=3).ties, 3)

    def test_newer_effects_are_used_if_they_run_else_the_older_ones(self):
        """Catches: newer effects ignored, an entry lost because only its newer effects are unknown,
        or such an entry named as a problem."""
        future = [{"trigger": V.DEATHRATTLE, "action": "action of the future"}]
        better = [{"trigger": V.DEATHRATTLE, "action": V.GET_CARDS, "count": 1}]
        given = self.effects({"FAKE_B1": {"effects": DEATH, "newer_effects": future},
                              "FAKE_B2": {"effects": DEATH, "newer_effects": better}})
        catalog, problems = usable_catalog(self.cards, given)
        self.assertEqual((catalog["FAKE_B1"]["effects"], catalog["FAKE_B2"]["effects"], problems), (DEATH, better, {}))

    def test_everything_this_app_knows_stays(self):
        """Catches: a type no loaded minion has yet, a golden name or every minion taken for unknown."""
        given = self.effects({"FAKE_B1": [
            {"trigger": V.DEATHRATTLE, "action": V.GAME_BUFF, "group": group, "attack": 1, "health": 0}
            for group in ("Quilboar", "Made Up Cat (golden)", V.EVERY_MINION)]})
        self.assertEqual(usable_catalog(self.cards, given), (given, {}))
