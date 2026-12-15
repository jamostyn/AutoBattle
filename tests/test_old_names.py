"""Saved warbands when new card data renames or drops a card. Made-up cards, temp folders."""

import json
import unittest
from unittest import mock

from autobattle import catalog_minions
from autobattle.catalog_minions import add_catalog_minions
from autobattle.card_file import CardInfo
from autobattle.library import Library
from autobattle.models import Minion, Slot, Warband
from autobattle.old_names import keep_old_names
from autobattle.simulate import run_many
from tests.helpers import TempFolderCase


def card(card_id, name, attack=2):
    return CardInfo(card_id, name, "MINION", 1, attack, 3, ["BEAST"], [], "text", False, battlegrounds=True, pool=True)


def data(*cards):
    return {c.card_id: c for c in cards}


OLD = data(card("A", "Old Cat"), card("B", "Gone Dog", attack=5), card("C", "Same Bird"))
NEW = data(card("A", "New Cat", attack=9), card("C", "Same Bird"), card("D", "Extra"))
EFFECTS = {"B": {"effects": [{"trigger": "deathrattle", "action": "summon", "minion_card": "C", "count": 1}], "keywords": []}}


class OldNames(TempFolderCase):
    def start(self, cards, effects=EFFECTS):
        """What happens at program start: the saved library, the catalog, then the old names."""
        self.library = Library.load(self.tmp / "library.json")
        add_catalog_minions(self.library, cards, effects if "B" in cards else {})
        return keep_old_names(self.library, cards, effects, self.tmp / "state" / "names.json")

    def save_warband(self, *names):
        self.library.put_warband(Warband("Mine", 1, [Slot(n) for n in names]))
        self.library.save()
        return (self.tmp / "library.json").read_bytes()

    def test_warbands_survive_a_renamed_and_a_removed_card_without_being_changed(self):
        """Catches: new card data breaking saved warbands, or the fix writing into the user's own file."""
        self.assertEqual(self.start(OLD), [])
        saved = self.save_warband("Old Cat", "Gone Dog", "Same Bird")
        for _ in range(2):   # the names stay known at every later start
            lines = self.start(NEW)
            self.assertEqual(len(lines), 2)
            self.assertIn("'Old Cat' is now called 'New Cat'; warband 'Mine'", lines[0])
            self.assertIn("'Gone Dog' is no longer in the card data", lines[1])
            minions = self.library.minions
            self.assertEqual((minions["Old Cat"].attack, minions["Gone Dog"].attack), (9, 5))
            self.assertEqual(len(minions["Gone Dog"].effects), 1)
            self.assertFalse(minions["Old Cat"].pool or minions["Gone Dog"].pool)   # never drawn at random
            warband = self.library.warbands["Mine"]
            self.assertEqual(run_many(minions, warband, Warband("B", 1, [Slot("Extra")]), runs=5, seed=1).errors, 0)
            self.assertEqual((self.tmp / "library.json").read_bytes(), saved)
            self.library.save()   # the program saves all the time: still nothing of it in the file
            self.assertEqual((self.tmp / "library.json").read_bytes(), saved)

    def test_names_survive_skipped_versions_and_the_return_of_a_card(self):
        """Catches: remembering only the version just before, or a returned card staying on its old numbers."""
        self.start(OLD)
        self.save_warband("Old Cat", "Gone Dog")
        self.start(data(card("C", "Same Bird")))
        self.start(NEW)
        self.assertEqual(self.library.minions["Old Cat"].attack, 9)
        self.assertEqual(self.start(data(*OLD.values())), [])

    def test_a_summon_made_by_the_user_counts_too(self):
        """Catches: only warbands being looked after."""
        self.start(OLD)
        self.library.put_minion(Minion("Caller", 1, 1, 1, effects=[
            {"trigger": "deathrattle", "action": "summon", "minion": "Gone Dog", "count": 1}]))
        self.library.save()
        self.assertIn("'Caller' uses it", self.start(NEW)[0])
        self.assertIn("Gone Dog", self.library.minions)

    def test_a_name_that_now_means_another_card_is_said(self):
        """Catches: a warband silently fighting with a different card that took over the name."""
        self.start(OLD)
        self.save_warband("Old Cat")
        for _ in range(2):   # said at every start, not once
            self.assertIn("different card", self.start(data(card("Z", "Old Cat")))[0])
        self.assertEqual(self.start(OLD), [])

    def test_effects_go_with_the_old_name(self):
        """Catches: a minion 'as it last was' fighting without its effect, and nobody being told."""
        self.start(OLD)
        self.save_warband("Gone Dog")
        self.assertIn("as it last was", self.start(NEW, {})[0])
        self.assertEqual(len(self.library.minions["Gone Dog"].effects), 1)
        self.assertIn("without its effects", self.start(data(card("D", "Extra")), {})[0])

    def test_a_copied_deathrattle_keeps_its_name(self):
        """Catches: an attached card's copied deathrattle silently doing nothing after an update."""
        self.start(OLD)
        self.library.put_warband(Warband("Mine", 1, [Slot("Same Bird", attached=[
            {"card": "x", "name": "x", "count": 1, "values": [], "copies": "Gone Dog"}])]))
        self.library.save()
        self.assertIn("Gone Dog", self.start(NEW)[0])

    def test_the_users_own_minions_and_matches_are_saved_as_they_were(self):
        """Catches: names that collide putting card-file minions into the user's file, or the user's own match
        of a card being lost when that card leaves the data."""
        self.start(OLD)
        for name in ("Extra", "Extra (D)", "My Dog"):
            self.library.put_minion(Minion(name, 1, 7, 7, effects=[
                {"trigger": "deathrattle", "action": "summon", "minion": "Same Bird", "count": 1}]))
        self.library.card_ids["B"] = "My Dog"
        saved = self.save_warband("Gone Dog", "Extra")
        for cards in (NEW, OLD, NEW):
            self.start(cards)
            self.library.save()
            self.assertEqual((self.tmp / "library.json").read_bytes(), saved)
        self.assertEqual(self.library.minions["Extra"].attack, 7)
        real, made = catalog_minions.minion_from_card, []

        def stops(info, library, name):
            if made:
                raise KeyError("odd")
            made.append(real(info, library, name=name))
        with mock.patch.object(catalog_minions, "minion_from_card", stops):
            library = Library.load(self.tmp / "library.json")
            with self.assertRaises(KeyError):
                add_catalog_minions(library, NEW, {})
        library.save()
        self.assertEqual((self.tmp / "library.json").read_bytes(), saved)

    def test_no_card_data_or_a_damaged_names_file_loses_nothing(self):
        """Catches: a start without card data wiping the names, or a damaged file stopping the program."""
        self.start(OLD)
        names = self.tmp / "state" / "names.json"
        before = names.read_bytes()
        self.assertEqual(self.start({}), [])
        self.assertEqual(names.read_bytes(), before)
        for text in ("{", "[]", '{"x": 1}', '{"x": {"odd": 1}}'):
            names.write_text(text)
            self.assertEqual(self.start(OLD), [])
            self.assertEqual(json.loads(names.read_text()).keys(), json.loads(before).keys())
        self.assertEqual(len(list(names.parent.glob("*.bad*"))), 4)   # each kept, none over another
        newer = json.loads(before)
        for entry in newer.values():
            entry["card"]["from_a_newer_app"] = 1
        names.write_text(json.dumps(newer))
        self.start(OLD)
        self.assertEqual(len(list(names.parent.glob("*.bad*"))), 4)


if __name__ == "__main__":
    unittest.main()
