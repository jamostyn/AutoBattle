"""Saving, loading and the rules that keep the library consistent."""

import inspect
import tempfile
import unittest
from pathlib import Path

from autobattle import actions, combat, vocabulary as V
from autobattle.library import Library
from autobattle.models import Warband, DataError, Slot, describe_effect, validate_effect
from autobattle.simulate import run_many

from .helpers import mk


class LibraryCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "library.json"
        self.library = Library.load(self.path)
        self.library.put_minion(mk("Tok", 1, 1))
        self.library.put_minion(mk("Nest", 0, 2, tier=2, types=["Beast"], keywords=[V.TAUNT], effects=[
            {"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Tok", "count": 2}]))
        self.library.put_warband(Warband("Left", 3, [Slot("Nest", attack=4, health=5), Slot("Tok")]))


class FileTests(LibraryCase):
    def test_save_then_load_gives_the_same_library(self):
        """Catches: a field dropped or renamed on the way to or from the file."""
        self.library.add_type("Robot")
        self.library.save()
        loaded = Library.load(self.path)
        self.assertEqual((loaded.types, loaded.minions, loaded.warbands),
                         (self.library.types, self.library.minions, self.library.warbands))

    def test_damaged_file_gives_a_clear_error(self):
        """Catches: a crash with a raw traceback, or silently starting empty over a broken file."""
        self.path.write_text("{not json", encoding="utf-8")
        with self.assertRaisesRegex(DataError, "Could not read the library file"):
            Library.load(self.path)


class ConsistencyTests(LibraryCase):
    def test_rename_follows_into_warbands_and_summons(self):
        """Catches: a rename leaving warbands or summon effects pointing at a name that is gone."""
        self.library.put_minion(mk("Token", 1, 1), old_name="Tok")
        self.assertNotIn("Tok", self.library.minions)
        self.assertEqual(self.library.warbands["Left"].slots[1].minion, "Token")
        self.assertEqual(self.library.minions["Nest"].effects[0]["minion"], "Token")

    def test_summons_inside_a_given_effect_are_checked_and_renamed(self):
        """Catches: a minion given 'Deathrattle: summon X' left pointing at an old
        name, deleted while still needed, or saved with an unknown X."""
        given = {"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Tok", "count": 1}
        self.library.put_minion(mk("Giver", 1, 1, effects=[
            {"trigger": V.DEATHRATTLE, "action": V.GRANT, "target": V.RANDOM_OTHER_FRIEND, "effect": given}]))
        self.library.put_minion(mk("Token", 1, 1), old_name="Tok")
        self.assertEqual(self.library.minions["Giver"].effects[0]["effect"]["minion"], "Token")
        self.assertTrue(any("Giver" in user for user in self.library.minion_users("Token")))
        with self.assertRaisesRegex(DataError, "not in the library"):
            self.library.put_minion(mk("Bad", 1, 1, effects=[
                {"trigger": V.DEATHRATTLE, "action": V.GRANT, "target": V.RANDOM_OTHER_FRIEND,
                 "effect": {**given, "minion": "Nobody"}}]))

    def test_delete_refused_while_in_use(self):
        """Catches: deleting a minion a warband or summon still needs."""
        with self.assertRaisesRegex(DataError, "still used by"):
            self.library.delete_minion("Tok")
        self.assertIn("Tok", self.library.minions)

    def test_bad_minions_are_rejected(self):
        """Catches: saving a minion the combat engine cannot run."""
        bad = [
            mk("Dup", 1, 1, keywords=["flying"]),
            mk("Dup", 1, 1, types=["Unicorn"]),
            mk("Dup", 1, 0),
            mk("Dup", 1, 1, tier=V.MAX_TIER + 1),
            mk("Dup", 1, 1, effects=[
                {"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Ghost", "count": 1}]),
            mk("Dup", 1, 1, effects=[
                {"trigger": V.DEATHRATTLE, "action": V.DAMAGE, "target": V.ALL_FRIENDS, "amount": 1}]),
            mk("Dup", 1, 1, effects=[
                {"trigger": V.AVENGE, "action": V.BUFF, "target": V.SELF, "attack": 1, "health": 1}]),
            mk("Dup", 1, 1, effects=[
                {"trigger": V.DEATHRATTLE, "action": V.DAMAGE, "target": V.ALL_ENEMIES, "amount": 1,
                 "type": "Beast"}]),
            mk("Dup", 1, 1, effects=[
                {"trigger": V.DEATHRATTLE, "action": V.GIVE_KEYWORD, "target": V.SELF, "keyword": "flying"}]),
            mk("Tok", 5, 5),  # name already taken
        ]
        for minion in bad:
            with self.subTest(minion=minion), self.assertRaises(DataError):
                self.library.put_minion(minion)

    def test_warband_rules(self):
        """Catches: warbands with unknown minions or more minions than the board holds."""
        with self.assertRaises(DataError):
            self.library.put_warband(Warband("Bad", 1, [Slot("Ghost")]))
        with self.assertRaises(DataError):
            self.library.put_warband(Warband("Big", 1, [Slot("Tok")] * (V.BOARD_SIZE + 1)))

    def test_type_in_use_cannot_be_removed(self):
        """Catches: removing a type that minions still carry."""
        with self.assertRaises(DataError):
            self.library.remove_type("Beast")


class AgreementTests(unittest.TestCase):
    def test_every_action_has_a_runner(self):
        """Catches: an action added to the vocabulary that the engine cannot run (or the reverse)."""
        self.assertEqual(set(actions.ACTION_RUNNERS), set(V.ACTIONS))

    def test_every_keyword_is_used_by_the_engine(self):
        """Catches: a keyword offered in the menu that combat.py never looks at."""
        source = inspect.getsource(combat) + inspect.getsource(actions)
        names = {value: name for name, value in vars(V).items() if isinstance(value, str)}
        for keyword in V.KEYWORDS:
            self.assertIn(f"V.{names[keyword]}", source, f"the engine ignores {keyword}")

    def test_every_trigger_is_used_by_the_engine(self):
        """Catches: a trigger offered in the menu that never fires."""
        source = inspect.getsource(combat) + inspect.getsource(actions)
        names = {value: name for name, value in vars(V).items() if isinstance(value, str)}
        for trigger in V.TRIGGERS:
            self.assertIn(f"V.{names[trigger]}", source, f"the engine ignores {trigger}")

    def test_targets_only_exist_for_real_actions(self):
        """Catches: a target list for an action that does not exist."""
        self.assertLessEqual(set(V.TARGETS), set(V.ACTIONS))


class SimulateTests(LibraryCase):
    def test_counts_add_up_and_seed_repeats(self):
        """Catches: battles left out of the totals, or a seed that does not repeat a run."""
        self.library.put_minion(mk("Brute", 2, 3))
        self.library.put_warband(Warband("Right", 1, [Slot("Brute"), Slot("Brute")]))
        args = (self.library.minions, self.library.warbands["Left"], self.library.warbands["Right"])
        first, second = run_many(*args, runs=60, seed=5), run_many(*args, runs=60, seed=5)
        self.assertEqual(first, second)
        self.assertEqual(first.wins_a + first.wins_b + first.ties, 60)

    def test_one_sided_matchup_is_all_wins(self):
        """Catches: wins credited to the wrong side."""
        self.library.put_minion(mk("Giant", 50, 50))
        self.library.put_warband(Warband("Right", 1, [Slot("Giant")]))
        stats = run_many(self.library.minions, self.library.warbands["Left"],
                         self.library.warbands["Right"], runs=20, seed=1)
        self.assertEqual((stats.wins_b, stats.percent(stats.wins_b)), (20, 100.0))
        swapped = run_many(self.library.minions, self.library.warbands["Right"],
                           self.library.warbands["Left"], runs=20, seed=1)
        self.assertEqual((swapped.wins_a, swapped.wins_b), (20, 0))


if __name__ == "__main__":
    unittest.main()


def minimal_effect(action, **extra):
    """The smallest effect of this action that passes the checks: its
    required fields with plain values (vocabulary.ACTION_FIELDS)."""
    sample = {"minion": "X", "count": 1, "attack": 1, "health": 1, "amount": 1, "script": "s",
              "keyword": V.DIVINE_SHIELD, "pick": next(iter(V.HAND_PICKS)),
              "group": "Beast", "counter": 1, "at_most": 15, "parts": ["X", "Y"],
              "effect": {"trigger": V.START_OF_COMBAT, "action": V.DAMAGE, "target": V.ALL_ENEMIES, "amount": 1}}
    trigger = V.ALWAYS if action in V.ALWAYS_ACTIONS else V.START_OF_COMBAT
    effect = {"trigger": trigger, "action": action}
    for name in V.ACTION_FIELDS[action][0]:
        effect[name] = next(iter(V.TARGETS[action])) if name == "target" else sample[name]
    effect.update(extra)
    return effect


def sample_value(name):
    if name == V.OVERFLOW:
        return {"trigger": V.DEATHRATTLE, "action": V.DAMAGE, "target": V.ALL_ENEMIES, "amount": 1}
    if name == V.WITH_KEYWORD:
        return V.TAUNT
    if name == V.TIER_PARITY:
        return "odd"
    return True if name in V.SWITCHES else {"type": "Beast", "group": "Beast", "attack": 1, "health": 1}.get(name, 1)


class FieldTableTests(unittest.TestCase):
    """vocabulary.ACTION_FIELDS: the one list of what each action takes."""

    def test_table_agrees_with_the_other_lists(self):
        """Catches: an action missing from the table, targets or counters
        listed for an action the table does not give them to, or a switch no
        action uses."""
        self.assertEqual(set(V.ACTION_FIELDS), set(V.ACTIONS))
        self.assertEqual({a for a, (req, _) in V.ACTION_FIELDS.items() if "target" in req}, set(V.TARGETS))
        for action, fields in V.COUNTER_FIELDS.items():
            required, optional = V.ACTION_FIELDS[action]
            self.assertLessEqual(set(fields), required | optional, action)
        used = set().union(*(opt for _, opt in V.ACTION_FIELDS.values())) | V.COMMON_FIELDS
        self.assertLessEqual(V.SWITCHES, used)

    def test_each_action_takes_its_own_fields_and_refuses_the_rest(self):
        """Catches: a field accepted on an action that ignores it (the bug
        class this table exists for), or an action refusing its own fields."""
        every = set().union(*(req | opt for req, opt in V.ACTION_FIELDS.values()))
        for action, (required, optional) in V.ACTION_FIELDS.items():
            validate_effect(minimal_effect(action))
            self.assertTrue(describe_effect(minimal_effect(action)))
            for name in optional:
                extra = {name: sample_value(name)}
                if name == V.EXCEPT_SUMMONED:
                    extra.update(trigger=V.AVENGE, avenge=2)
                validate_effect(minimal_effect(action, **extra))
            for name in every - required - optional:
                with self.assertRaises(DataError, msg=f"{action} + {name}"):
                    validate_effect(minimal_effect(action, **{name: sample_value(name)}))
            for name in required:
                effect = minimal_effect(action)
                del effect[name]
                with self.assertRaises(DataError, msg=f"{action} without {name}"):
                    validate_effect(effect)

    def test_typos_are_refused(self):
        """Catches: a misspelt field saved and then ignored in battle."""
        with self.assertRaisesRegex(DataError, "does not use 'atack'"):
            validate_effect(minimal_effect(V.BUFF, atack=2))
        with self.assertRaisesRegex(DataError, "Only an avenge effect"):  # count with no avenge trigger
            validate_effect(minimal_effect(V.BUFF, avenge=3))
