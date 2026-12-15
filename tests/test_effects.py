"""Triggers, targets, actions and custom effect files. Each test says which mistake it catches.

Most fights use a side with no attack, so only one side ever swings and the
result does not depend on a coin flip."""

import random
import tempfile
import time
from dataclasses import replace
import unittest
from unittest import mock
from pathlib import Path

from autobattle import vocabulary as V
from autobattle.actions import ACTION_RUNNERS, Moment, pick_targets
from autobattle.auras import refresh_auras
from autobattle.combat import Battle, Side, make_fighter
from autobattle.custom import EXAMPLES_DIR, load_scripts
from autobattle.simulate import run_many, summary_lines
from autobattle.models import (DataError, PlayerCard, Slot, Warband, describe_effect, validate_effect,
                               validate_minion, validate_player_card)

from .helpers import SEEDS, attack_lines, battle, mk


def fx(trigger, action, **fields):
    return {"trigger": trigger, "action": action, **fields}


def hit_all(amount, trigger):
    return fx(trigger, V.DAMAGE, target=V.ALL_ENEMIES, amount=amount)


def winners(side_a, side_b, **kwargs):
    return {battle(side_a, side_b, seed, **kwargs).run().winner for seed in SEEDS}


class AttackTriggerTests(unittest.TestCase):
    def test_on_attack_fires_before_damage(self):
        """Catches: 'whenever this attacks' firing after the hit (the 1-attack minion would need 5 swings)."""
        hitter = mk("H", 1, 50, effects=[fx(V.ON_ATTACK, V.BUFF, target=V.SELF, attack=4, health=0)])
        result = battle([hitter], [mk("Wall", 0, 5)]).run()
        self.assertEqual((result.winner, len(attack_lines(result))), ("A", 1))

    def test_when_attacked_fires_before_damage(self):
        """Catches: 'whenever this is attacked' not firing (1 hit kills) or firing after damage (also 1 hit)."""
        wall = mk("Wall", 0, 3, effects=[fx(V.WHEN_ATTACKED, V.BUFF, target=V.SELF, attack=0, health=1)])
        result = battle([mk("H", 3, 50)], [wall]).run()
        self.assertEqual(len(attack_lines(result)), 2)

    def test_after_attack_fires_after_damage(self):
        """Catches: 'after this attacks' never firing."""
        hitter = mk("H", 1, 5, effects=[hit_all(1, V.AFTER_ATTACK)])
        result = battle([hitter], [mk("E", 0, 2, keywords=[V.TAUNT]), mk("F", 0, 1)]).run()
        self.assertEqual((result.winner, len(attack_lines(result))), ("A", 1))

    def test_after_attack_skipped_when_attacker_died(self):
        """Catches: 'after this attacks' running for a minion that died attacking (it would summon a 5/5 and win)."""
        brave = mk("Brave", 1, 1, effects=[fx(V.AFTER_ATTACK, V.SUMMON, minion="Tok", count=1)])
        self.assertEqual(winners([brave], [mk("E", 1, 3)], extra=[mk("Tok", 5, 5)]), {"B"})

    def test_kills_and_overkill(self):
        """Catches: kill effects not firing, or overkill firing on an exact kill (final attack would differ from 5)."""
        killer = mk("K", 3, 30, effects=[
            fx(V.KILLS, V.BUFF, target=V.SELF, attack=1, health=0),
            fx(V.OVERKILL, V.BUFF, target=V.SELF, attack=1, health=0)])
        fight = battle([killer], [mk("E1", 0, 3, keywords=[V.TAUNT]), mk("E2", 0, 2)])
        fight.run()
        # E1: exact kill (+1). E2: 4 damage into 2 health is overkill (+1 +1).
        self.assertEqual(fight.sides[0].fighters[0].attack, 6)


class DamageTriggerTests(unittest.TestCase):
    def test_when_damaged_fires_while_alive(self):
        """Catches: 'whenever this takes damage' never firing (the wall would slowly die)."""
        wall = mk("Wall", 0, 4, effects=[hit_all(1, V.WHEN_DAMAGED)])
        self.assertEqual(winners([wall], [mk("H", 1, 2)]), {"A"})

    def test_shield_pop_is_not_damage_but_tells_friends(self):
        """Catches: a blocked hit counting as damage, or shield loss not telling friends."""
        guard = mk("Guard", 0, 5, keywords=[V.STEALTH], effects=[hit_all(5, V.FRIEND_LOSES_SHIELD)])
        shield = mk("Shield", 0, 1, keywords=[V.DIVINE_SHIELD],
                    effects=[fx(V.WHEN_DAMAGED, V.SUMMON, minion="Tok", count=1)])
        result = battle([guard, shield], [mk("H", 1, 5)], extra=[mk("Tok", 1, 1)]).run()
        self.assertEqual(result.winner, "A")
        self.assertNotIn("Tok", " ".join(result.log))


class FriendTriggerTests(unittest.TestCase):
    def test_friend_dies(self):
        """Catches: 'after a friendly minion dies' never firing."""
        watcher = mk("Watch", 0, 5, keywords=[V.STEALTH], effects=[hit_all(5, V.FRIEND_DIES)])
        self.assertEqual(winners([watcher, mk("Fodder", 0, 1)], [mk("H", 1, 3)]), {"A"})

    def test_avenge_fires_after_x_deaths_not_each(self):
        """Catches: avenge never firing (B wins at 5 health) or firing on every death (A wins at 8)."""
        def fight(enemy_health):
            avenger = mk("Av", 0, 9, keywords=[V.STEALTH], effects=[hit_all(5, V.AVENGE) | {"avenge": 2}])
            return winners([avenger, mk("F1", 0, 1), mk("F2", 0, 1)], [mk("H", 1, enemy_health)])
        self.assertEqual((fight(5), fight(8)), ({"A"}, {"B"}))

    def test_avenge_counter_restarts(self):
        """Catches: avenge not restarting its count (4 deaths would fire it 3 times, not 2)."""
        avenger = mk("Av", 0, 20, keywords=[V.STEALTH], effects=[hit_all(1, V.AVENGE) | {"avenge": 2}])
        fodder = [mk(f"F{i}", 0, 1) for i in range(4)]
        result = battle([avenger, *fodder], [mk("H", 1, 100)]).run()
        self.assertEqual(sum("Av - Avenge" in line for line in result.log), 2)

    def test_friend_summoned_can_buff_the_new_minion(self):
        """Catches: summon events not firing, or 'the minion that set it off' pointing elsewhere."""
        mama = mk("Mama", 0, 5, keywords=[V.STEALTH], effects=[
            fx(V.FRIEND_SUMMONED, V.BUFF, target=V.EVENT_MINION, attack=5, health=5)])
        nest = mk("Nest", 0, 1, effects=[fx(V.DEATHRATTLE, V.SUMMON, minion="Tok", count=1)])
        self.assertEqual(winners([mama, nest], [mk("H", 1, 3)], extra=[mk("Tok", 1, 1)]), {"A"})


class ActionTests(unittest.TestCase):
    def test_give_keyword(self):
        """Catches: give-keyword doing nothing (the 1/1s would trade into a tie)."""
        giver = mk("G", 1, 1, effects=[fx(V.START_OF_COMBAT, V.GIVE_KEYWORD, target=V.SELF,
                                          keyword=V.DIVINE_SHIELD)])
        self.assertEqual(winners([giver], [mk("E", 1, 1)]), {"A"})

    def test_times_repeats_the_effect(self):
        """Catches: 'times' ignored (1 damage would not kill the 0/3)."""
        pinger = mk("P", 0, 1, effects=[fx(V.START_OF_COMBAT, V.DAMAGE, target=V.RANDOM_ENEMY,
                                           amount=1, times=3)])
        result = battle([pinger], [mk("E", 0, 3)]).run()
        self.assertEqual((result.winner, attack_lines(result)), ("A", []))

    def test_repeated_summons_line_up_to_the_right(self):
        """Catches: repeated summons stacking in front of each other or of the summoner."""
        maker = mk("Maker", 0, 9, effects=[fx(V.START_OF_COMBAT, V.SUMMON, minion="Tok", count=1, times=2)])
        fight = battle([maker, mk("End", 0, 1)], [mk("E", 0, 1)], extra=[mk("Tok", 0, 1)])
        fight.run()
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["Maker", "Tok", "Tok", "End"])


class HelperScriptTests(unittest.TestCase):
    def test_file_without_run_is_reported_and_not_executed(self):
        """Catches: a helper script in the effects folder being run at app start just to find it has no run()."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "helper.py").write_text("open(%r, 'w').write('ran')\n" % str(Path(folder, "proof")))
            with self.assertRaisesRegex(DataError, "needs a function: def run"):
                load_scripts([folder])
            self.assertFalse(Path(folder, "proof").exists())


class OrderTests(unittest.TestCase):
    def test_deathrattle_summons_keep_their_order(self):
        """Catches: a later summon (built-in or from an effect file) landing left of an earlier one."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "make_first.py").write_text("def run(ctx):\n    ctx.summon('First')\n")
            scripts = load_scripts([folder])
        nest = mk("Nest", 0, 1, effects=[fx(V.DEATHRATTLE, V.CUSTOM, script="make_first"),
                                         fx(V.DEATHRATTLE, V.SUMMON, minion="Second", count=1),
                                         fx(V.DEATHRATTLE, V.SUMMON, minion="Third", count=1)])
        # Nobody can attack: the enemy's start-of-combat ping kills Nest, then the board is left alone.
        pinger = mk("Ping", 0, 1, effects=[fx(V.START_OF_COMBAT, V.DAMAGE, target=V.LEFTMOST_ENEMY, amount=1)])
        fight = battle([nest, mk("End", 0, 9)], [pinger],
                       extra=[mk(n, 0, 9) for n in ("First", "Second", "Third")], scripts=scripts)
        fight.run()
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["First", "Second", "Third", "End"])


class TargetTests(unittest.TestCase):
    """Which fighters each target rule picks, on a fixed board."""

    def setUp(self):
        self.friends = [make_fighter(mk(n, a, h, types=t)) for n, a, h, t in
                        [("L", 1, 5, ["Beast"]), ("Me", 3, 2, []), ("R", 1, 6, ["Beast"]), ("Far", 2, 6, [])]]
        self.foes = [make_fighter(mk(n, a, h)) for n, a, h in [("X", 2, 4), ("Y", 7, 9), ("Z", 7, 4)]]
        side, enemy = Side("A", 1, self.friends), Side("B", 1, self.foes)
        rng = random.Random(0)
        self.battle = type("FakeBattle", (), {"rng": rng, "last_targets": {},
                                              "choose": staticmethod(rng.choice)})()
        self.moment = Moment(self.friends[1], side, enemy, 2, event_minion=self.foes[0])

    def names(self, target, **extra):
        return [f.name for f in pick_targets(self.battle, {"target": target, **extra}, self.moment)]

    def test_each_fixed_target_rule(self):
        """Catches: a target rule picking the wrong minions."""
        expected = {
            V.SELF: ["Me"], V.ALL_FRIENDS: ["L", "Me", "R", "Far"], V.OTHER_FRIENDS: ["L", "R", "Far"],
            V.ADJACENT_FRIENDS: ["L", "R"], V.LEFTMOST_FRIEND: ["L"], V.RIGHTMOST_FRIEND: ["Far"],
            V.EVENT_MINION: ["X"], V.ALL_ENEMIES: ["X", "Y", "Z"], V.LEFTMOST_ENEMY: ["X"],
            V.RIGHTMOST_ENEMY: ["Z"], V.STRONGEST_ENEMY: ["Y"],
            V.ALL_OTHER_MINIONS: ["L", "R", "Far", "X", "Y", "Z"],
            # Ties go to the leftmost: R beats Far on health, L beats R on attack, X beats Z.
            V.FRIEND_TO_LEFT: ["L"], V.FRIEND_TO_RIGHT: ["R"], V.LEFT_AND_RIGHTMOST_FRIENDS: ["L", "Far"],
            V.HIGHEST_ATTACK_FRIEND: ["Me"], V.HIGHEST_HEALTH_FRIEND: ["R"],
            V.LOWEST_ATTACK_FRIEND: ["L"], V.LOWEST_HEALTH_FRIEND: ["Me"],
            V.HIGHEST_HEALTH_ENEMY: ["Y"], V.LOWEST_HEALTH_ENEMY: ["X"],
            V.EVENT_NEIGHBOURS: ["Y"], V.EVENT_AND_NEIGHBOURS: ["X", "Y"],
        }
        for target, names in expected.items():
            with self.subTest(target=target):
                self.assertEqual(self.names(target), names)

    def test_random_rules_pick_one_from_the_right_group(self):
        """Catches: a random rule picking several, or from the wrong side, or itself when told 'other'."""
        groups = {V.RANDOM_FRIEND: {"L", "Me", "R", "Far"}, V.RANDOM_OTHER_FRIEND: {"L", "R", "Far"},
                  V.RANDOM_ENEMY: {"X", "Y", "Z"}}
        for target, group in groups.items():
            for _ in range(20):
                picked = self.names(target)
                self.assertEqual(len(picked), 1)
                self.assertIn(picked[0], group)

    def test_side_rules_after_the_owner_died(self):
        """Catches: 'to the left/right of this' losing track once the owner is off the board."""
        self.moment.side.fighters.remove(self.friends[1])  # Me died at position 1
        self.moment.position = 1
        self.assertEqual((self.names(V.FRIEND_TO_LEFT), self.names(V.FRIEND_TO_RIGHT)), (["L"], ["R"]))

    def test_edges_and_single_minion(self):
        """Catches: a wrap-around at the board's edge, or a lone minion picked twice."""
        self.moment.owner = self.friends[0]
        self.assertEqual(self.names(V.FRIEND_TO_LEFT), [])
        del self.moment.side.fighters[1:]
        self.assertEqual(self.names(V.LEFT_AND_RIGHTMOST_FRIENDS), ["L"])

    def test_event_neighbours_on_either_side_or_gone(self):
        """Catches: neighbours looked up on the wrong side, or a removed minion's old neighbours."""
        self.moment.event_minion = self.friends[2]  # R, a friend
        self.assertEqual(self.names(V.EVENT_NEIGHBOURS), ["Me", "Far"])
        dead = self.foes[1]  # Y dies and leaves the board
        dead.health = 0
        self.moment.enemy.fighters.remove(dead)
        self.moment.event_minion = dead
        self.assertEqual(self.names(V.EVENT_AND_NEIGHBOURS), [])

    def test_type_filter(self):
        """Catches: the type limit being ignored."""
        self.assertEqual(self.names(V.ALL_FRIENDS, type="Beast"), ["L", "R"])
        self.moment.owner = self.friends[0]  # L: its right neighbour Me is not a Beast
        self.assertEqual(self.names(V.FRIEND_TO_RIGHT, type="Beast"), [])

    def test_every_target_has_a_rule(self):
        """Catches: a target offered in the form that pick_targets cannot handle."""
        for target in {**V.FRIEND_TARGETS, **V.DAMAGE_TARGETS}:
            self.names(target)  # a missing rule raises KeyError


class SafetyTests(unittest.TestCase):
    def test_endless_effect_loop_ends_as_tie(self):
        """Catches: two minions that damage each other on every hit running forever or crashing."""
        def pinger(name):
            return mk(name, 0, 10000, effects=[
                fx(V.START_OF_COMBAT, V.DAMAGE, target=V.RANDOM_ENEMY, amount=1),
                fx(V.WHEN_DAMAGED, V.DAMAGE, target=V.RANDOM_ENEMY, amount=1)])
        fight = battle([pinger("P1")], [pinger("P2")])
        result = fight.run()
        self.assertIsNone(result.winner)
        self.assertGreater(fight.effect_runs, V.MAX_EFFECT_RUNS)


class CustomEffectTests(unittest.TestCase):
    def setUp(self):
        self.scripts = load_scripts([EXAMPLES_DIR])

    def test_example_files_load(self):
        """Catches: the example effect files failing to load or losing their description."""
        self.assertEqual(sorted(self.scripts), ["gain_attackers_attack", "hit_random_enemy_for_own_attack"])
        self.assertIn("attacker", self.scripts["gain_attackers_attack"].description)

    def test_custom_effect_runs_in_battle(self):
        """Catches: custom effects never being run, or run without the event minion."""
        wall = mk("Wall", 0, 50, effects=[fx(V.WHEN_ATTACKED, V.CUSTOM, script="gain_attackers_attack")])
        fight = battle([wall], [mk("H", 3, 50)], scripts=self.scripts)
        fight.run()
        self.assertGreaterEqual(fight.sides[0].fighters[0].attack, 3)

    def test_missing_or_broken_file_gives_a_clear_error(self):
        """Catches: a missing effect file or a bug inside one crashing with no hint of which file."""
        wall = mk("Wall", 0, 5, effects=[fx(V.START_OF_COMBAT, V.CUSTOM, script="nope")])
        with self.assertRaisesRegex(DataError, "'nope' was not found"):
            battle([wall], [mk("H", 1, 1)], scripts=self.scripts).run()
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "oops.py").write_text("def run(ctx):\n    return 1 / 0\n")
            scripts = load_scripts([folder])
        wall.effects[0]["script"] = "oops"
        with self.assertRaisesRegex(DataError, "'oops' failed"):
            battle([wall], [mk("H", 1, 1)], scripts=scripts).run()

    def test_mistake_reported_by_ctx_keeps_its_own_message(self):
        """Catches: a clear message from ctx (bad keyword) buried under a generic 'failed' wrapper."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "fly.py").write_text("def run(ctx):\n    ctx.give_keyword(ctx.me, 'flying')\n")
            scripts = load_scripts([folder])
        wall = mk("Wall", 0, 5, effects=[fx(V.START_OF_COMBAT, V.CUSTOM, script="fly")])
        with self.assertRaises(DataError) as caught:
            battle([wall], [mk("H", 1, 1)], scripts=scripts).run()
        self.assertTrue(str(caught.exception).startswith("Unknown keyword 'flying'"))

    def test_load_problems_name_the_file(self):
        """Catches: two files with one name, a file with no run(), or a typo in a file going unreported."""
        cases = {"twice": ("def run(ctx): pass\n", True), "norun": ("X = 1\n", False),
                 "typo": ("def run(ctx) pass\n", False)}
        for name, (code, duplicate) in cases.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as one, \
                    tempfile.TemporaryDirectory() as two:
                Path(one, f"{name}.py").write_text(code)
                if duplicate:
                    Path(two, f"{name}.py").write_text(code)
                with self.assertRaisesRegex(DataError, name):
                    load_scripts([one, two])

    def test_files_starting_with_underscore_are_skipped(self):
        """Catches: helper or draft files being offered as effects."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "_draft.py").write_text("X = 1\n")
            self.assertEqual(load_scripts([folder]), {})



def player_battle(side_a, side_b, cards_a=(), values=None, seed=0):
    """A battle where side A also has player cards (PlayerCard objects)."""
    minions = {m.name: m for m in [*side_a, *side_b]}
    extras = [{"card": "", "name": c.name, "kind": c.kind, "values": values or [],
               "player_card": c.name} for c in cards_a]
    warband_a = Warband("A", 1, [Slot(m.name) for m in side_a], extras=extras)
    warband_b = Warband("B", 1, [Slot(m.name) for m in side_b])
    return Battle(minions, warband_a, warband_b, rng=random.Random(seed), keep_log=True,
                  player_cards={c.name: c for c in cards_a})


class CounterTests(unittest.TestCase):
    def test_buff_and_damage_add_the_owners_counter(self):
        """Catches: counters ignored, the wrong counter used, or a missing one crashing."""
        grow = fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=0, counters={"attack": 2})
        minions = {"G": mk("G", 1, 1, effects=[grow]), "Wall": mk("Wall", 0, 50)}
        fight = Battle(minions, Warband("A", 1, [Slot("G", values=[5, 3])]),
                       Warband("B", 1, [Slot("Wall")]), rng=random.Random(0))
        fight._start_of_combat()
        self.assertEqual(fight.sides[0].fighters[0].attack, 1 + 1 + 3)
        plain = Battle(minions, Warband("A", 1, [Slot("G")]), Warband("B", 1, [Slot("Wall")]))
        plain._start_of_combat()
        self.assertEqual(plain.sides[0].fighters[0].attack, 2)
        zap = fx(V.START_OF_COMBAT, V.DAMAGE, target=V.ALL_ENEMIES, amount=1, counters={"amount": 1})
        minions["Z"] = mk("Z", 0, 1, effects=[zap])
        fight = Battle(minions, Warband("A", 1, [Slot("Z", values=[4])]), Warband("B", 1, [Slot("Wall")]))
        fight._start_of_combat()
        self.assertEqual(fight.sides[1].fighters[0].health, 45)

    def test_a_logged_counter_replaces_the_number(self):
        """Catches: odds from out-of-date card data: the game log's own amount (the counters) ignored, added on
        top of the old number, or a minion with no logged counters (summoned, built by hand) getting 0."""
        grow = fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=5, health=5,
                  counters={"attack": 1, "health": 2}, **{V.LOGGED_AMOUNT: True})
        minions = {"G": mk("G", 1, 1, effects=[grow]), "Wall": mk("Wall", 0, 50)}
        for values, expected in (([6, 6], (7, 7)), ([1, 0], (2, 1)), (None, (6, 6)), ([0, 0], (6, 6))):
            with self.subTest(values=values):
                fight = Battle(minions, Warband("A", 1, [Slot("G", values=values)]),
                               Warband("B", 1, [Slot("Wall")]), rng=random.Random(0))
                fight._start_of_combat()
                g = fight.sides[0].fighters[0]
                self.assertEqual((g.attack, g.health), expected)
        self.assertIn("counter 1 (else 5)", describe_effect(grow))

    def test_counter_validation(self):
        """Catches: counters on fields or actions that cannot use them."""
        with self.assertRaisesRegex(DataError, "does not use 'counters'"):
            validate_effect(fx(V.START_OF_COMBAT, V.GIVE_KEYWORD, target=V.SELF, keyword=V.TAUNT,
                               counters={"keyword": 1}))
        with self.assertRaisesRegex(DataError, "Unknown counter"):
            validate_effect(fx(V.START_OF_COMBAT, V.DAMAGE, target=V.ALL_ENEMIES, amount=1,
                               counters={"amount": 4}))


class DoubleHealth:
    """A stand-in effect file: the owner doubles its own health."""
    @staticmethod
    def run(ctx):
        ctx.buff(ctx.me, 0, ctx.me.health)


class PlayerCardTests(unittest.TestCase):
    def test_start_of_combat_runs_before_minions(self):
        """Catches: player cards ignored, or running after the minions' start of combat."""
        card = PlayerCard("Pow", V.HERO_POWER, [fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS,
                                                    attack=0, health=2)])
        doubler = fx(V.START_OF_COMBAT, V.CUSTOM, script="double")
        fight = player_battle([mk("M", 0, 1, effects=[doubler])], [mk("Wall", 0, 5)], [card])
        fight.scripts = {"double": DoubleHealth}
        fight._start_of_combat()
        self.assertEqual(fight.sides[0].fighters[0].health, (1 + 2) * 2)
        self.assertIn("Pow", "\n".join(fight.log))

    def test_friend_triggers_and_avenge(self):
        """Catches: player cards missing 'friend dies' events or not counting avenge."""
        watch = PlayerCard("Watch", V.TRINKET, [
            fx(V.FRIEND_DIES, V.BUFF, target=V.ALL_FRIENDS, attack=1, health=0),
            fx(V.AVENGE, V.SUMMON, avenge=2, minion="Tok", count=1)])
        side_a = [mk("Fodder", 0, 1), mk("Fodder2", 0, 1), mk("Big", 0, 50)]
        killer = mk("Killer", 1, 100, effects=[fx(V.START_OF_COMBAT, V.DAMAGE, target=V.ALL_ENEMIES,
                                                  amount=1)])
        fight = player_battle(side_a, [killer], [watch])
        fight.minions["Tok"] = mk("Tok", 0, 1)
        fight._start_of_combat()
        # A player card's avenge summon lands where the last death was (left of Big).
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["Tok", "Big"])
        self.assertEqual(fight.sides[0].fighters[1].attack, 2)  # +1 for each of the 2 deaths

    def test_player_card_summons_go_to_the_right_end(self):
        """Catches: a player card's summons landing on the left of the board."""
        card = PlayerCard("Call", V.HERO_POWER, [fx(V.START_OF_COMBAT, V.SUMMON, minion="Tok", count=1)])
        fight = player_battle([mk("M", 0, 1), mk("N", 0, 1)], [mk("Wall", 0, 5)], [card])
        fight.minions["Tok"] = mk("Tok", 0, 1)
        fight._start_of_combat()
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["M", "N", "Tok"])

    def test_friend_summoned_reaches_player_cards(self):
        """Catches: 'after a friendly minion is summoned' not reaching player cards."""
        card = PlayerCard("Greet", V.TRINKET, [fx(V.FRIEND_SUMMONED, V.BUFF, target=V.EVENT_MINION,
                                                   attack=5, health=0)])
        maker = mk("Maker", 0, 9, effects=[fx(V.START_OF_COMBAT, V.SUMMON, minion="Tok", count=1)])
        fight = player_battle([maker], [mk("Wall", 0, 5)], [card])
        fight.minions["Tok"] = mk("Tok", 0, 1)
        fight._start_of_combat()
        self.assertEqual(fight.sides[0].fighters[1].attack, 5)

    def test_unlinked_or_unknown_cards_are_ignored(self):
        """Catches: crashing on an imported card that has no library player card."""
        warband = Warband("A", 1, [Slot("M")], extras=[{"card": "X", "kind": V.TRINKET, "values": []}])
        fight = Battle({"M": mk("M", 1, 1)}, warband, Warband("B", 1, [Slot("M")]))
        self.assertEqual(fight.sides[0].players, [])

    def test_player_card_counters_reach_its_effects(self):
        """Catches: a player card's counters from the log not used by its effects."""
        card = PlayerCard("Grow", V.PLAYER_ENCHANTMENT, [fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS,
                                                            attack=0, health=0,
                                                            counters={"attack": 1, "health": 2})])
        fight = player_battle([mk("M", 1, 1)], [mk("Wall", 0, 5)], [card], values=[7, 2])
        fight._start_of_combat()
        self.assertEqual((fight.sides[0].fighters[0].attack, fight.sides[0].fighters[0].health), (8, 3))

    def test_validation(self):
        """Catches: player cards accepting triggers or targets that need a minion owner."""
        with self.assertRaisesRegex(DataError, "cannot use the trigger"):
            validate_player_card(PlayerCard("P", V.TRINKET, [fx(V.DEATHRATTLE, V.SUMMON, minion="T", count=1)]))
        with self.assertRaisesRegex(DataError, "cannot target"):
            validate_player_card(PlayerCard("P", V.TRINKET, [fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF,
                                                                attack=1, health=1)]))
        with self.assertRaisesRegex(DataError, "Unknown player card kind"):
            validate_player_card(PlayerCard("P", "sticker"))



def attached_battle(effects, count=1, values=None, card_values=None):
    """Side A: one 0/1 minion carrying an attached card with these effects."""
    card = PlayerCard("Charm", V.ATTACHED, effects)
    minions = {"Host": mk("Host", 0, 1), "Tok": mk("Tok", 0, 1), "Wall": mk("Wall", 0, 50)}
    entry = {"card": "X", "count": count, "values": card_values or [], "player_card": "Charm"}
    warband_a = Warband("A", 1, [Slot("Host", values=values, attached=[entry])])
    return Battle(minions, warband_a, Warband("B", 1, [Slot("Wall")]), rng=random.Random(0),
                  player_cards={"Charm": card})


class AttachedTests(unittest.TestCase):
    def test_attached_deathrattle_runs_once_per_copy(self):
        """Catches: attached effects ignored, or the copy count ignored."""
        fight = attached_battle([fx(V.DEATHRATTLE, V.SUMMON, minion="Tok", count=1)], count=2)
        fight.sides[0].fighters[0].health = 0
        fight._resolve_deaths(fight.sides[0], fight.sides[1])
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["Tok", "Tok"])

    def test_all_types_gift_makes_its_host_every_type_named_in_the_fight(self):
        """Catches: the all-types rule ignored (host not buffed as a Quilboar), a minion name or 'every minion'
        taken for a type, the reborn copy keeping the types the gift gave (the gift stays behind)."""
        pal = mk("Pal", 1, 5, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS, type="Quilboar",
                                          attack=1, health=1),
                                       fx(V.DEATHRATTLE, V.GAME_BUFF, group="Pal", attack=1, health=1),
                                       fx(V.DEATHRATTLE, V.GAME_BUFF, group=V.EVERY_MINION, attack=1, health=1)])
        card = PlayerCard("Amalgam", V.ATTACHED, [fx(V.ALWAYS, V.ALL_TYPES)])
        validate_player_card(card)
        entry = {"card": "A", "count": 1, "values": [], "player_card": "Amalgam"}
        minions = {"Host": mk("Host", 2, 2, keywords=[V.REBORN]), "Pal": pal, "Plain": mk("Plain", 2, 2),
                   "Boar": mk("Boar", 0, 1, types=["Beast"]), "Wall": mk("Wall", 0, 50)}
        fight = Battle(minions, Warband("A", 1, [Slot("Host", attached=[entry]), Slot("Pal"), Slot("Plain")]),
                       Warband("B", 1, [Slot("Wall")]), rng=random.Random(0), player_cards={"Amalgam": card})
        self.assertEqual(sorted(fight.every_type), ["Beast", "Quilboar"])
        side, enemy = fight.sides
        fight._start_of_combat()
        self.assertEqual([(f.name, f.attack) for f in side.fighters], [("Host", 3), ("Pal", 1), ("Plain", 2)])
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        back = side.fighters[0]
        self.assertEqual((back.name, back.health), ("Host", 1))
        self.assertEqual(back.template.types, [])

    def test_every_hero_power_starts_before_any_minions_start_of_combat(self):
        """Catches: one side's minions starting before the other side's hero power (the sides' order is random)."""
        power = PlayerCard("Power", V.HERO_POWER, [fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS, attack=1, health=0)])
        foe = mk("Foe", 1, 9, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=0)])
        for seed in SEEDS:
            fight = player_battle([mk("Mine", 1, 9)], [foe], [power], seed=seed)
            fight._start_of_combat()
            self.assertEqual([line.split(" - ")[0].strip() for line in fight.log], ["A: Power", "B: Foe"], seed)

    def test_a_first_start_of_combat_runs_before_the_minions_and_its_deaths_right_after(self):
        """Catches: a 'first' effect run in board order (after the minion on its left), its deaths handled only
        after every Start of Combat, the copy brought back running Start of Combat (destroyed again)."""
        mark = PlayerCard("Mark", V.ATTACHED, [fx(V.START_OF_COMBAT, V.DESTROY, target=V.SELF, return_copy=True,
                                                 first=True)])
        validate_player_card(mark)
        left = mk("Left", 1, 9, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=0,
                                            plus_stat={"attack": "attack"})])   # doubles its attack
        right = mk("Right", 1, 1, effects=[fx(V.DEATHRATTLE, V.BUFF, target=V.ALL_FRIENDS, attack=4, health=0),
                                           fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=100, health=0)])
        entry = {"card": "M", "count": 1, "values": [], "player_card": "Mark"}
        minions = {"Left": left, "Right": right, "Wall": mk("Wall", 0, 50)}
        fight = Battle(minions, Warband("A", 1, [Slot("Left"), Slot("Right", attached=[entry])]),
                       Warband("B", 1, [Slot("Wall")]), rng=random.Random(0), keep_log=True,
                       player_cards={"Mark": mark})
        fight._start_of_combat()
        side = fight.sides[0]
        self.assertEqual(side.fighters[0].attack, 10)        # (1 + 4) doubled: the deathrattle came first
        self.assertEqual(sum("Right dies" in line for line in fight.log), 1)
        self.assertEqual([(f.name, f.attack) for f in side.fighters], [("Left", 10), ("Right", 1)])  # no second SoC
        with self.assertRaisesRegex(DataError, "Start of Combat"):
            validate_effect(fx(V.DEATHRATTLE, V.DESTROY, target=V.SELF, first=True))

    def test_gift_gives_its_hosts_attack_to_a_friend_on_death(self):
        """Catches: a deathrattle carried by an enchantment (a made-up gift) not firing, or giving the wrong stat."""
        gift = [fx(V.DEATHRATTLE, V.BUFF, target=V.RANDOM_OTHER_FRIEND, attack=0, health=0, plus_stat={"attack": "attack"})]
        card = PlayerCard("Gift", V.ATTACHED, gift)
        entry = {"card": "G", "count": 1, "values": [], "player_card": "Gift"}
        minions = {"Host": mk("Host", 6, 3), "Pal": mk("Pal", 1, 5), "Wall": mk("Wall", 0, 50)}
        fight = Battle(minions, Warband("A", 1, [Slot("Host", attached=[entry]), Slot("Pal")]),
                       Warband("B", 1, [Slot("Wall")]), rng=random.Random(0), player_cards={"Gift": card})
        side, enemy = fight.sides
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([(f.name, f.attack) for f in side.fighters], [("Pal", 7)])

    def test_gift_triples_the_hosts_stats_at_start_of_combat(self):
        """Catches: 'triple' coming out as double (or quadruple) through the own-stat words."""
        gift = [fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=0,
                   plus_stat={"attack": "twice_attack", "health": "twice_health"})]
        fight = attached_battle(gift)
        host = fight.sides[0].fighters[0]
        host.attack, host.health = 3, 4
        fight._start_of_combat()
        self.assertEqual((host.attack, host.health), (9, 12))

    def test_attached_effect_uses_its_own_counters(self):
        """Catches: an attached card's effect reading the host's counters instead of its own."""
        fight = attached_battle([fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=0,
                                    counters={"attack": 1})], values=[100], card_values=[4])
        fight._start_of_combat()
        self.assertEqual(fight.sides[0].fighters[0].attack, 4)

    def test_attached_deathrattle_uses_its_own_counters(self):
        """Catches: a deathrattle from an attached card reading the host's counters."""
        fight = attached_battle([fx(V.DEATHRATTLE, V.DAMAGE, target=V.ALL_ENEMIES, amount=1,
                                    counters={"amount": 1})], values=[100], card_values=[5])
        fight.sides[0].fighters[0].health = 0
        fight._resolve_deaths(fight.sides[0], fight.sides[1])
        self.assertEqual(fight.sides[1].fighters[0].health, 50 - 6)

    def test_unlinked_attachments_add_nothing(self):
        warband = Warband("A", 1, [Slot("Host", attached=[{"card": "X", "count": 3, "values": []}])])
        fight = Battle({"Host": mk("Host", 0, 1)}, warband, Warband("B", 1, [Slot("Host")]))
        self.assertEqual(fight.sides[0].fighters[0].attached_effects, [])

    def test_reborn_copy_comes_back_without_attachments(self):
        """Catches: a reborn minion keeping effects from cards attached to its first life."""
        fight = attached_battle([fx(V.DEATHRATTLE, V.SUMMON, minion="Tok", count=1)])
        host = fight.sides[0].fighters[0]
        host.keywords.add(V.REBORN)
        host.health = 0
        fight._resolve_deaths(fight.sides[0], fight.sides[1])
        back = [f for f in fight.sides[0].fighters if f.name == "Host"][0]
        self.assertEqual(back.attached_effects, [])

    def test_attached_kind_may_use_minion_triggers(self):
        """Catches: attached cards refused deathrattle or 'this minion' (they act as their host)."""
        validate_player_card(PlayerCard("C", V.ATTACHED, [
            fx(V.DEATHRATTLE, V.BUFF, target=V.SELF, attack=1, health=1)]))



def kill(fight, *names):
    """Kill side A minions by name, one death round each, in this order."""
    for name in names:
        victim = next(f for f in fight.sides[0].fighters if f.name == name and f.alive)
        victim.health = 0
        fight._resolve_deaths(*fight.sides)


class PerCombatTests(unittest.TestCase):
    def grower(self, effect):
        return mk("Grow", 0, 10, effects=[effect])

    def test_limit_stops_after_n_runs(self):
        """Catches: 'the first time each combat' firing every time."""
        grow = self.grower(fx(V.FRIEND_DIES, V.BUFF, target=V.SELF, attack=1, health=0, limit=1))
        fight = battle([grow, mk("A", 0, 1), mk("B", 0, 1)], [mk("Wall", 0, 50)])
        kill(fight, "A", "B")
        self.assertEqual(fight.sides[0].fighters[0].attack, 1)

    def test_limit_counts_each_copy_and_owner_apart(self):
        """Catches: one shared count for two minions with the same limited effect."""
        grow = self.grower(fx(V.FRIEND_DIES, V.BUFF, target=V.SELF, attack=1, health=0, limit=1))
        fight = battle([grow, grow, mk("A", 0, 1), mk("B", 0, 1)], [mk("Wall", 0, 50)])
        kill(fight, "A", "B")
        self.assertEqual([f.attack for f in fight.sides[0].fighters], [1, 1])

    def test_event_type_filters_friend_deaths(self):
        """Catches: 'after a friendly Beast dies' firing for any minion."""
        grow = self.grower(fx(V.FRIEND_DIES, V.BUFF, target=V.SELF, attack=1, health=0, event_type="Beast"))
        fight = battle([grow, mk("Cat", 0, 1, types=["Beast"]), mk("Bot", 0, 1, types=["Mech"])],
                       [mk("Wall", 0, 50)])
        kill(fight, "Bot", "Cat")
        self.assertEqual(fight.sides[0].fighters[0].attack, 1)

    def test_typed_avenge_counts_only_that_type_and_respects_limit(self):
        """Catches: 'after 2 friendly Beasts die each combat' counting other deaths, or firing twice."""
        grow = self.grower(fx(V.AVENGE, V.BUFF, target=V.SELF, attack=1, health=0, avenge=2,
                              event_type="Beast", limit=1))
        cat, bot = mk("Cat", 0, 1, types=["Beast"]), mk("Bot", 0, 1, types=["Mech"])
        fight = battle([grow, cat, bot, cat, cat, cat], [mk("Wall", 0, 50)])
        kill(fight, "Cat", "Bot")
        self.assertEqual(fight.sides[0].fighters[0].attack, 0)  # one Beast so far
        kill(fight, "Cat")
        self.assertEqual(fight.sides[0].fighters[0].attack, 1)
        kill(fight, "Cat", "Cat")
        self.assertEqual(fight.sides[0].fighters[0].attack, 1)  # limit reached

    def test_space_waits_for_room_then_fires_once(self):
        """Catches: 'once you have space' firing on a full board, never, or more than once."""
        caller = mk("Caller", 0, 10, effects=[fx(V.HAS_SPACE, V.SUMMON, minion="Tok", count=1)])
        filler = mk("F", 0, 1)
        fight = battle([caller] + [filler] * 6, [mk("Wall", 0, 50)], extra=[mk("Tok", 0, 1)])
        fight._start_of_combat()
        self.assertNotIn("Tok", [f.name for f in fight.sides[0].fighters])
        kill(fight, "F")
        kill(fight, "F")
        self.assertEqual([f.name for f in fight.sides[0].fighters].count("Tok"), 1)

    def test_space_fires_at_start_and_for_player_cards(self):
        """Catches: no check at start of combat, or player cards left out."""
        card = PlayerCard("Call", V.HERO_POWER, [fx(V.HAS_SPACE, V.SUMMON, minion="Tok", count=2)])
        fight = player_battle([mk("M", 0, 1)], [mk("Wall", 0, 50)], [card])
        fight.minions["Tok"] = mk("Tok", 0, 1)
        fight._start_of_combat()
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["M", "Tok", "Tok"])

    def test_space_made_by_a_first_windfury_swing_waits_for_the_second(self):
        """Catches: a 'once you have space' summon placed between the two swings of a double attack
        (it could then be hit by the second), or not at all when the attacker dies in the first."""
        for health, swings in ((99, 2), (1, 1)):
            caller = mk("Caller", 1, 10, effects=[fx(V.HAS_SPACE, V.SUMMON, minion="Tok", count=1)])
            fight = battle([mk("Fast", 5, health, keywords=[V.WINDFURY])], [caller] + [mk("F", 1, 1)] * 6,
                           extra=[mk("Tok", 0, 1)])
            side, enemy = fight.sides
            enemy.fighters[1].keywords.add(V.TAUNT)   # the first swing kills this one
            fight._take_turn(side, enemy)
            lines = [line.split()[1] for line in fight.log if " attacks " in line or "Tok" in line and "is summoned" in line]
            self.assertEqual(lines, ["Fast"] * swings + ["Tok"])

    def test_deaths_caused_by_space_effects_are_resolved(self):
        """Catches: minions killed by a 'once you have space' effect left on the board."""
        bomber = mk("Bomb", 0, 10, effects=[fx(V.HAS_SPACE, V.DAMAGE, target=V.ALL_ENEMIES, amount=5)])
        fight = battle([bomber], [mk("E", 0, 1), mk("E", 0, 1)])
        fight._start_of_combat()
        self.assertEqual(fight.sides[1].fighters, [])

    def test_limit_also_holds_for_deathrattles(self):
        """Catches: a deathrattle ignoring its limit (e.g. after being set off by another effect)."""
        fight = battle([mk("D", 0, 1, effects=[fx(V.DEATHRATTLE, V.SUMMON, minion="Tok", count=1, limit=1)])],
                       [mk("Wall", 0, 50)], extra=[mk("Tok", 0, 1)])
        fight.sides[0].fighters[0].runs[0] = 1  # its one run this combat is used up
        kill(fight, "D")
        self.assertEqual(fight.sides[0].fighters, [])

    def test_type_filter_needs_a_minion(self):
        """Catches: a type-limited effect firing when there is no minion to check."""
        from autobattle.combat import _type_matches
        self.assertFalse(_type_matches({"event_type": "Beast"}, None))
        self.assertTrue(_type_matches({}, None))

    def test_limited_deathrattle_on_two_copies_of_an_attachment(self):
        """Catches: copies of an attached card sharing one per-combat count."""
        fight = attached_battle([fx(V.DEATHRATTLE, V.SUMMON, minion="Tok", count=1, limit=1)], count=2)
        kill(fight, "Host")
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["Tok", "Tok"])

    def test_validation_and_description(self):
        """Catches: a type filter on a trigger with no friendly minion, a zero limit, or the
        limit missing from the shown text."""
        with self.assertRaisesRegex(DataError, "friendly minion type"):
            validate_effect(fx(V.DEATHRATTLE, V.SUMMON, minion="X", count=1, event_type="Beast"))
        with self.assertRaisesRegex(DataError, "Most times each combat"):
            validate_effect(fx(V.DEATHRATTLE, V.SUMMON, minion="X", count=1, limit=0))
        text = describe_effect(fx(V.FRIEND_DIES, V.SUMMON, minion="X", count=1, event_type="Beast", limit=2))
        self.assertIn("[Beast only]", text)
        self.assertIn("at most 2 per combat", text)



def gem_battle(side_a, gems=None, extra=()):
    minions = {m.name: m for m in [*side_a, *extra, mk("Wall", 0, 50)]}
    warband_a = Warband("A", 1, [Slot(m.name) for m in side_a], gems=gems)
    return Battle(minions, warband_a, Warband("B", 1, [Slot("Wall")]), rng=random.Random(0))


class GemTests(unittest.TestCase):
    def test_gem_uses_the_imported_bonus_and_type_filter(self):
        """Catches: gems ignoring the player's bonus, or the type limit."""
        player = mk("P", 0, 5, effects=[fx(V.START_OF_COMBAT, V.PLAY_GEM, target=V.ALL_FRIENDS, type="Beast")])
        fight = gem_battle([player, mk("Cat", 1, 1, types=["Beast"])], gems=[2, 3])
        fight._start_of_combat()
        self.assertEqual([(f.attack, f.health) for f in fight.sides[0].fighters], [(0, 5), (4, 5)])

    def test_bonus_raised_in_combat_applies_to_later_gems(self):
        """Catches: a 'gems give more' effect not changing the gems that follow."""
        fight = gem_battle([mk("P", 0, 5, effects=[
            fx(V.START_OF_COMBAT, V.GEM_BONUS, attack=2, health=0),
            fx(V.START_OF_COMBAT, V.PLAY_GEM, target=V.SELF, times=2)])])
        fight._start_of_combat()
        self.assertEqual((fight.sides[0].fighters[0].attack, fight.sides[0].fighters[0].health), (6, 7))
        self.assertEqual((fight.sides[1].gem_attack, fight.sides[1].gem_health), V.GEM_BASE)

    def test_gem_played_on_this_passes_one_on_but_never_loops(self):
        """Catches: the 'gem played on this' trigger never firing, or two of them looping forever."""
        passer = mk("Pass", 0, 5, effects=[fx(V.GEM_PLAYED, V.PLAY_GEM, target=V.RANDOM_OTHER_FRIEND)])
        giver = mk("Give", 0, 5, effects=[fx(V.START_OF_COMBAT, V.PLAY_GEM, target=V.LEFTMOST_FRIEND)])
        fight = gem_battle([passer, passer, giver])
        fight._start_of_combat()
        attacks = [f.attack for f in fight.sides[0].fighters]
        # The first passer got one gem and passed exactly one on (to a random other friend).
        self.assertEqual((attacks[0], sum(attacks)), (1, 2))

    def test_two_passers_pass_once_each(self):
        """Catches: two 'gem played on this' minions passing gems back and forth forever."""
        right = mk("PassR", 0, 5, effects=[fx(V.GEM_PLAYED, V.PLAY_GEM, target=V.FRIEND_TO_RIGHT)])
        left = mk("PassL", 0, 5, effects=[fx(V.GEM_PLAYED, V.PLAY_GEM, target=V.FRIEND_TO_LEFT)])
        giver = mk("Give", 0, 5, effects=[fx(V.START_OF_COMBAT, V.PLAY_GEM, target=V.LEFTMOST_FRIEND)])
        fight = gem_battle([right, left, giver])
        fight._start_of_combat()
        self.assertEqual([f.attack for f in fight.sides[0].fighters], [1, 1, 0])

    def test_gem_bonus_can_add_a_counter(self):
        fight = gem_battle([mk("P", 0, 5)])
        side = fight.sides[0]
        owner = side.fighters[0]
        owner.values = [3]
        from autobattle.actions import gem_bonus
        gem_bonus(fight, fx(V.START_OF_COMBAT, V.GEM_BONUS, attack=1, health=0,
                            counters={"attack": 1, "health": 1}),
                  Moment(owner, side, fight.sides[1], 1))
        self.assertEqual((side.gem_attack, side.gem_health), (V.GEM_BASE[0] + 4, V.GEM_BASE[1] + 3))

    def test_validation_and_description(self):
        """Catches: a gem effect with numbers it should not have accepted, or a wrong line."""
        validate_effect(fx(V.DEATHRATTLE, V.PLAY_GEM, target=V.ALL_FRIENDS, type="Beast"))
        with self.assertRaisesRegex(DataError, "needs 'attack'"):
            validate_effect(fx(V.DEATHRATTLE, V.GEM_BONUS, health=1))
        with self.assertRaisesRegex(DataError, "Gem attack"):
            validate_effect(fx(V.DEATHRATTLE, V.GEM_BONUS, attack=-1, health=1))
        self.assertIn("play a gem on all friendly minions of type Beast",
                      describe_effect(fx(V.DEATHRATTLE, V.PLAY_GEM, target=V.ALL_FRIENDS, type="Beast")))
        self.assertIn("gems give an extra +1/+2",
                      describe_effect(fx(V.DEATHRATTLE, V.GEM_BONUS, attack=1, health=2)))



class BonusKeywordTests(unittest.TestCase):
    def test_random_bonus_keyword_is_one_it_lacks(self):
        """Catches: a random keyword it already has (a wasted gain), or one outside the bonus list."""
        for seed in SEEDS:
            me = mk("Me", 0, 5, keywords=[k for k in V.BONUS_KEYWORDS if k != V.REBORN],
                    effects=[fx(V.START_OF_COMBAT, V.GIVE_KEYWORD, target=V.SELF, keyword=V.RANDOM_BONUS_KEYWORD)])
            fight = battle([me], [mk("Wall", 0, 50)], seed=seed)
            fight._start_of_combat()
            self.assertEqual(fight.sides[0].fighters[0].keywords, set(V.BONUS_KEYWORDS))

    def test_random_bonus_keyword_when_it_has_all(self):
        me = mk("Me", 0, 5, keywords=list(V.BONUS_KEYWORDS),
                effects=[fx(V.START_OF_COMBAT, V.GIVE_KEYWORD, target=V.SELF, keyword=V.RANDOM_BONUS_KEYWORD)])
        fight = battle([me], [mk("Wall", 0, 50)])
        fight._start_of_combat()
        self.assertEqual(fight.sides[0].fighters[0].keywords, set(V.BONUS_KEYWORDS))

    def test_remove_takes_only_bonus_keywords(self):
        """Catches: removal missing a keyword, or taking one that is not a bonus keyword."""
        wiper = mk("Wipe", 0, 5, effects=[fx(V.START_OF_COMBAT, V.REMOVE_KEYWORDS, target=V.ALL_ENEMIES)])
        foe = mk("Foe", 0, 50, keywords=[V.TAUNT, V.DIVINE_SHIELD, V.REBORN, V.RESILIENT, V.CLEAVE])
        fight = battle([wiper], [foe])
        fight._start_of_combat()
        self.assertEqual(fight.sides[1].fighters[0].keywords, {V.CLEAVE})

    def test_remove_takes_only_the_named_keywords(self):
        """Catches: named keywords ignored (all taken), or a minion that halves twice staying resilient."""
        wiper = mk("Wipe", 0, 5, effects=[fx(V.START_OF_COMBAT, V.REMOVE_KEYWORDS, target=V.ALL_ENEMIES,
                                             keywords=[V.TAUNT, V.RESILIENT])])
        foe = mk("Foe", 0, 50, keywords=[V.TAUNT, V.DIVINE_SHIELD, V.RESILIENT, V.RESILIENT_TWICE])
        fight = battle([wiper], [foe])
        fight._start_of_combat()
        self.assertEqual(fight.sides[1].fighters[0].keywords, {V.DIVINE_SHIELD})
        for bad in ([], ["no such"], V.TAUNT):
            with self.assertRaises(DataError):
                validate_effect(fx(V.RALLY, V.REMOVE_KEYWORDS, target=V.EVENT_MINION, keywords=bad))
        self.assertIn("remove taunt, resilient from", describe_effect(wiper.effects[0]))

    def test_summon_passes_bonus_keywords_only_when_asked(self):
        """Catches: summons missing the owner's bonus keywords, or getting its other keywords."""
        for keep, expected in ((True, {V.TAUNT, V.WINDFURY}), (False, set())):
            extra = {V.KEEP_KEYWORDS: True} if keep else {}
            maker = mk("Maker", 0, 5, keywords=[V.TAUNT, V.WINDFURY, V.CLEAVE],
                       effects=[fx(V.START_OF_COMBAT, V.SUMMON, minion="Tok", count=1, **extra)])
            fight = battle([maker], [mk("Wall", 0, 50)], extra=[mk("Tok", 0, 1)])
            fight._start_of_combat()
            self.assertEqual(fight.sides[0].fighters[1].keywords, expected)

    def test_per_type_repeats_for_each_living_type(self):
        """Catches: 'for each of your minion types' counting minions, dead ones, or ignoring times."""
        me = mk("Me", 0, 5, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=0,
                                        per_type=True, times=2)])
        cats = [mk("Cat", 0, 1, types=["Beast"]), mk("Cat2", 0, 1, types=["Beast"]),
                mk("Bot", 0, 1, types=["Mech", "Beast"]), mk("Gone", 0, 1, types=["Demon"])]
        fight = battle([me, *cats], [mk("Wall", 0, 50)])
        fight.sides[0].fighters[-1].health = 0
        fight._start_of_combat()
        self.assertEqual(fight.sides[0].fighters[0].attack, 4)  # Beast, Mech: 2 types x 2 times

    def test_validation_and_description(self):
        """Catches: switches set on the wrong action or to odd values, or missing from the line."""
        with self.assertRaisesRegex(DataError, "'buff' does not use 'keep_keywords'"):
            validate_effect(fx(V.DEATHRATTLE, V.BUFF, target=V.SELF, attack=1, health=1, keep_keywords=True))
        with self.assertRaisesRegex(DataError, "true or left out"):
            validate_effect(fx(V.DEATHRATTLE, V.BUFF, target=V.SELF, attack=1, health=1, per_type=1))
        validate_effect(fx(V.DEATHRATTLE, V.REMOVE_KEYWORDS, target=V.EVENT_MINION))
        self.assertIn("a random bonus keyword", describe_effect(
            fx(V.DEATHRATTLE, V.GIVE_KEYWORD, target=V.SELF, keyword=V.RANDOM_BONUS_KEYWORD)))
        self.assertIn("with this minion's bonus keywords for each of your minion types", describe_effect(
            fx(V.DEATHRATTLE, V.SUMMON, minion="X", count=1, keep_keywords=True, per_type=True)))



class RallyTests(unittest.TestCase):
    def test_rally_fires_each_attack_before_the_hit(self):
        """Catches: Rally never firing, firing after damage, or only once with windfury."""
        striker = mk("Strike", 1, 50, keywords=[V.WINDFURY],
                     effects=[fx(V.RALLY, V.BUFF, target=V.SELF, attack=10, health=0)])
        fight = battle([striker], [mk("Wall", 0, 100)])
        fight._attack(fight.sides[0].fighters[0], fight.sides[0], fight.sides[1])
        self.assertEqual(fight.sides[1].fighters[0].health, 100 - 11)  # buff landed before the hit
        fight._attack(fight.sides[0].fighters[0], fight.sides[0], fight.sides[1])
        self.assertEqual(fight.sides[0].fighters[0].attack, 21)



class GapTests(unittest.TestCase):
    def test_previous_targets_reuse_one_random_pick(self):
        """Catches: two parts of one card's effect landing on different random minions."""
        for seed in SEEDS:
            me = mk("Me", 0, 5, effects=[
                fx(V.START_OF_COMBAT, V.BUFF, target=V.RANDOM_OTHER_FRIEND, attack=2, health=2),
                fx(V.START_OF_COMBAT, V.GIVE_KEYWORD, target=V.PREVIOUS_TARGETS, keyword=V.DIVINE_SHIELD)])
            fight = battle([me, mk("A", 0, 1), mk("B", 0, 1), mk("C", 0, 1)], [mk("Wall", 0, 50)], seed=seed)
            fight._start_of_combat()
            changed = [f for f in fight.sides[0].fighters if f.attack == 2]
            self.assertEqual(len(changed), 1)
            self.assertEqual([f for f in fight.sides[0].fighters if V.DIVINE_SHIELD in f.keywords], changed)

    def test_previous_targets_after_a_summon_are_the_newcomers(self):
        """Catches: 'summon two, give them +X' buffing someone else, or nothing."""
        me = mk("Me", 3, 1, effects=[fx(V.DEATHRATTLE, V.SUMMON, minion="Tok", count=2),
                                     fx(V.DEATHRATTLE, V.BUFF, target=V.PREVIOUS_TARGETS, attack=0, health=0,
                                        plus_stat={"attack": "attack"})])
        fight = battle([me, mk("Other", 0, 5)], [mk("Wall", 0, 50)], extra=[mk("Tok", 1, 1)])
        fight.sides[0].fighters[0].health = 0
        fight._resolve_deaths(*fight.sides)
        self.assertEqual([(f.name, f.attack) for f in fight.sides[0].fighters], [("Tok", 4), ("Tok", 4), ("Other", 0)])

    def test_previous_targets_skip_the_dead(self):
        """Catches: a 'same target' buff bringing back a minion the effect before just killed."""
        me = mk("Me", 0, 5, effects=[fx(V.START_OF_COMBAT, V.DAMAGE, target=V.ALL_ENEMIES, amount=3),
                                     fx(V.START_OF_COMBAT, V.BUFF, target=V.PREVIOUS_TARGETS, attack=0, health=5)])
        fight = battle([me], [mk("Foe", 0, 2), mk("Wall", 0, 50)])
        fight._start_of_combat()
        self.assertEqual([f.name for f in fight.sides[1].fighters], ["Wall"])

    def test_previous_targets_belong_to_one_owner(self):
        """Catches: one minion's 'same target' picking up another minion's last pick."""
        first = mk("First", 0, 5, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=0)])
        second = mk("Second", 0, 5, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.PREVIOUS_TARGETS, attack=5, health=0)])
        fight = battle([first, second], [mk("Wall", 0, 50)])
        fight._start_of_combat()
        self.assertEqual([f.attack for f in fight.sides[0].fighters], [1, 0])

    def test_damage_equal_to_own_attack(self):
        """Catches: the owner's stat not added, or a dead owner's stats lost."""
        striker = mk("Striker", 6, 1, effects=[fx(V.DEATHRATTLE, V.DAMAGE, target=V.HIGHEST_HEALTH_ENEMY,
                                                amount=0, plus_stat={"amount": "attack"})])
        fight = battle([striker], [mk("Big", 0, 20), mk("Small", 0, 5)])
        fight.sides[0].fighters[0].attack = 7
        fight.sides[0].fighters[0].health = 0
        fight._resolve_deaths(*fight.sides)
        self.assertEqual([f.health for f in fight.sides[1].fighters], [13, 5])

    def test_summon_with_set_stats_and_counters(self):
        """Catches: set stats ignored, a counter not added, or a 0-health summon."""
        maker = mk("Maker", 0, 5, effects=[fx(V.START_OF_COMBAT, V.SUMMON, minion="Tok", count=1,
                                              attack=1, health=0, counters={"health": 1})])
        fight = battle([maker], [mk("Wall", 0, 50)], extra=[mk("Tok", 9, 9)])
        fight.sides[0].fighters[0].values = [4]
        fight._start_of_combat()
        self.assertEqual(str(fight.sides[0].fighters[1]), "Tok 1/4")
        fight = battle([mk("M", 0, 5, effects=[fx(V.START_OF_COMBAT, V.SUMMON, minion="Tok", count=1,
                                                   counters={"attack": 1})])],
                       [mk("Wall", 0, 50)], extra=[mk("Tok", 9, 9)])
        fight.sides[0].fighters[0].values = [2]
        fight._start_of_combat()
        self.assertEqual(str(fight.sides[0].fighters[1]), "Tok 2/9")  # a counter alone sets that stat
        fight = battle([mk("M", 0, 5, effects=[fx(V.START_OF_COMBAT, V.SUMMON, minion="Tok", count=1, health=0)])],
                       [mk("Wall", 0, 50)], extra=[mk("Tok", 9, 9)])
        fight._start_of_combat()
        self.assertEqual(str(fight.sides[0].fighters[1]), "Tok 9/1")

    def test_any_minion_dies_watches_both_sides(self):
        """Catches: 'any minion dies' firing only for friends, or not at all."""
        watcher = mk("Watcher", 0, 5, effects=[fx(V.ANY_DIES, V.BUFF, target=V.SELF, attack=1, health=0)])
        fight = battle([watcher, mk("Friend", 0, 1)], [mk("Foe", 0, 1), mk("Wall", 0, 50)])
        fight.sides[0].fighters[1].health = 0
        fight.sides[1].fighters[0].health = 0
        fight._resolve_deaths(*fight.sides)
        self.assertEqual(fight.sides[0].fighters[0].attack, 2)

    def test_validation_and_description(self):
        """Catches: an own stat on a field that cannot take it, or the line hiding it."""
        with self.assertRaisesRegex(DataError, "does not use 'plus_stat'"):
            validate_effect(fx(V.DEATHRATTLE, V.GIVE_KEYWORD, target=V.SELF, keyword=V.TAUNT,
                               plus_stat={"keyword": "attack"}))
        with self.assertRaisesRegex(DataError, "Unknown stat"):
            validate_effect(fx(V.DEATHRATTLE, V.DAMAGE, target=V.ALL_ENEMIES, amount=0, plus_stat={"amount": "armor"}))
        with self.assertRaisesRegex(DataError, "Damage amount"):
            validate_effect(fx(V.DEATHRATTLE, V.DAMAGE, target=V.ALL_ENEMIES, amount=0))
        self.assertIn("deal 0+this minion's attack damage", describe_effect(
            fx(V.DEATHRATTLE, V.DAMAGE, target=V.ALL_ENEMIES, amount=0, plus_stat={"amount": "attack"})))
        self.assertIn("summon 1 x X as 1/0+counter 1", describe_effect(
            fx(V.DEATHRATTLE, V.SUMMON, minion="X", count=1, attack=1, health=0, counters={"health": 1})))



class AwakenTests(unittest.TestCase):
    """A hidden rule's avenge summon: numbers from counters, lands where the
    last death was, its own deaths not counted."""

    def rule(self, **extra):
        return PlayerCard("Rule", V.HIDDEN_RULE, [fx(V.AVENGE, V.SUMMON, avenge=2, minion="God", count=1,
                                                      attack=0, health=0, counters={"attack": 2, "health": 3},
                                                      event_type="Beast", **extra)])

    def test_god_wakes_with_counter_stats_where_the_last_death_was(self):
        """Catches: counter 3 not read, rightmost placement, or other types counted."""
        side_a = [mk("Big", 0, 50), mk("B1", 0, 1, types=["Beast"]), mk("M", 0, 1), mk("B2", 0, 1, types=["Beast"]),
                  mk("Big2", 0, 50)]
        killer = mk("Killer", 1, 100, effects=[fx(V.START_OF_COMBAT, V.DAMAGE, target=V.ALL_ENEMIES, amount=1)])
        fight = player_battle(side_a, [killer], [self.rule()], values=[2, 5, 7])
        fight.minions["God"] = mk("God", 1, 1, types=["Beast"])
        fight._start_of_combat()
        self.assertEqual([str(f) for f in fight.sides[0].fighters], ["Big 0/49", "God 5/7", "Big2 0/49"])

    def test_own_deaths_do_not_count_toward_waking_again(self):
        """Catches: a dying god counting toward its own next awakening."""
        for skip, woke in ((True, 1), (False, 2)):
            gods = [mk("God", 0, 1, types=["Beast"])]
            side_a = [mk("Big", 0, 50), *[mk(f"B{i}", 0, 1, types=["Beast"]) for i in range(3)]]
            fight = player_battle(side_a, [mk("Wall", 0, 50)], [self.rule(**({V.EXCEPT_SUMMONED: True} if skip else {}))],
                                  values=[2, 1, 1])
            fight.minions["God"] = gods[0]
            side = fight.sides[0]
            for name in ("B0", "B1"):  # two deaths: the god wakes
                next(f for f in side.fighters if f.name == name).health = 0
                fight._resolve_deaths(*fight.sides)
            next(f for f in side.fighters if f.name == "God").health = 0  # the god dies
            fight._resolve_deaths(*fight.sides)
            next(f for f in side.fighters if f.name == "B2").health = 0   # one more Beast
            fight._resolve_deaths(*fight.sides)
            self.assertEqual(sum(f.name == "God" for f in side.fighters), woke - 1)

    def test_validation_and_description(self):
        """Catches: the switch allowed where it means nothing, or hidden from the line."""
        with self.assertRaisesRegex(DataError, "Only an avenge summon"):
            validate_effect(fx(V.DEATHRATTLE, V.SUMMON, minion="X", count=1, **{V.EXCEPT_SUMMONED: True}))
        self.assertIn("its deaths don't count", describe_effect(
            fx(V.AVENGE, V.SUMMON, avenge=2, minion="X", count=1, **{V.EXCEPT_SUMMONED: True})))
        validate_effect(fx(V.START_OF_COMBAT, V.DAMAGE, target=V.ALL_ENEMIES, amount=1, counters={"amount": 3}))



class WokenMinionTests(unittest.TestCase):
    """'Give your woken minion +X/+Y': the stored stats grow, and the minion too if awake."""

    def setup(self, values):
        rule = PlayerCard("Rule", V.HIDDEN_RULE, [fx(V.AVENGE, V.SUMMON, avenge=1, minion="God", count=1,
                                                      attack=0, health=0, counters={"attack": 2, "health": 3})])
        fan = mk("Fan", 0, 5, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.WOKEN_MINION, attack=2, health=1)])
        fight = player_battle([fan, mk("Fodder", 0, 1), mk("Big", 0, 50)], [mk("Wall", 0, 50)], [rule], values=values)
        fight.minions["God"] = mk("God", 1, 1)
        return fight

    def test_stored_stats_grow_before_waking(self):
        """Catches: the buff lost when the minion is not awake yet, or a short counter list."""
        for values, woke in (([1, 5, 7], "God 7/8"), ([1], "God 2/1")):
            fight = self.setup(values)
            fight._start_of_combat()
            fight.sides[0].fighters[1].health = 0
            fight._resolve_deaths(*fight.sides)
            self.assertIn(woke, [str(f) for f in fight.sides[0].fighters])

    def test_awake_minion_and_stats_both_grow(self):
        """Catches: an awake woken minion not buffed, or other minions buffed."""
        fight = self.setup([1, 5, 7])
        fight.sides[0].fighters[1].health = 0
        fight._resolve_deaths(*fight.sides)  # wakes: God 5/7
        fight._start_of_combat()             # +2/+1 to the awake God and the stored stats
        self.assertEqual([str(f) for f in fight.sides[0].fighters], ["Fan 0/5", "God 7/8", "Big 0/50"])
        self.assertEqual(fight.sides[0].players[0].values, [1, 7, 8])

    def test_without_a_waking_card_nothing_happens(self):
        """Catches: a crash, or a random minion buffed, when no player card wakes anything."""
        fan = mk("Fan", 0, 5, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.WOKEN_MINION, attack=2, health=1)])
        fight = battle([fan, mk("God", 0, 5)], [mk("Wall", 0, 50)])
        fight._start_of_combat()
        self.assertEqual([str(f) for f in fight.sides[0].fighters], ["Fan 0/5", "God 0/5"])

    def test_only_counter_avenge_summons_wake(self):
        """Catches: any player-card summon treated as a woken minion."""
        maker = PlayerCard("Maker", V.TRINKET, [fx(V.FRIEND_DIES, V.SUMMON, minion="Tok", count=1)])
        fan = mk("Fan", 0, 5, effects=[fx(V.DEATHRATTLE, V.BUFF, target=V.WOKEN_MINION, attack=2, health=1)])
        fight = player_battle([mk("Tok", 0, 5), fan], [mk("Wall", 0, 50)], [maker])
        fight.sides[0].fighters[1].health = 0
        fight._resolve_deaths(*fight.sides)
        self.assertEqual([str(f) for f in fight.sides[0].fighters], ["Tok 0/5", "Tok 0/5"])

    def test_buff_all_other_minions_from_a_player_card(self):
        """Catches: 'give ALL minions +2 Attack' missing a side."""
        card = PlayerCard("Burn", V.HERO_POWER, [fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_OTHER_MINIONS,
                                                       attack=2, health=0)])
        fight = player_battle([mk("A", 1, 1)], [mk("B", 1, 1)], [card])
        fight._start_of_combat()
        self.assertEqual([f.attack for s in fight.sides for f in s.fighters], [3, 3])



class DestroyAndDeadTests(unittest.TestCase):
    def test_peak_stats_are_kept(self):
        """Catches: 'maximum stats' read as the stats at death."""
        f = make_fighter(mk("A", 3, 5))
        f.attack += 4
        f.health -= 4
        f.health += 1
        f.attack -= 2
        self.assertEqual((f.peak_attack, f.peak_health, f.attack, f.health), (7, 5, 5, 2))

    def test_peak_health_counts_damage_taken_before_a_buff(self):
        """Catches: highest health read from current health (5) instead of max health (7)."""
        fight = battle([mk("A", 5, 5)], [mk("Wall", 0, 50)])
        f = fight.sides[0].fighters[0]
        fight.deal(None, f, 3)
        f.attack += 2
        f.health += 2
        self.assertEqual((f.peak_attack, f.peak_health, f.health), (7, 7, 4))

    def test_only_one_summon_skipped_while_one_is_on_board(self):
        """Catches: a second copy summoned while one is awake, or the first one blocked."""
        maker = mk("Maker", 0, 5, effects=[fx(V.START_OF_COMBAT, V.SUMMON, minion="God", count=1, only_one=True)] * 2)
        fight = battle([maker], [mk("Wall", 0, 50)], extra=[mk("God", 1, 1)])
        fight._start_of_combat()
        self.assertEqual([f.name for f in fight.sides[0].fighters].count("God"), 1)
        with self.assertRaises(DataError):
            validate_effect(fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=1, only_one=True))

    def test_only_one_avenge_does_not_count_while_it_is_on_board(self):
        """Catches: deaths counted while the woken minion is out, so it comes back early."""
        waker = fx(V.AVENGE, V.SUMMON, minion="God", count=1, avenge=2, only_one=True, except_summoned=True)
        fight = battle([mk("Keeper", 0, 50, effects=[waker]), mk("A", 0, 1), mk("B", 0, 1), mk("C", 0, 1), mk("D", 0, 1)],
                       [mk("Wall", 0, 50)], extra=[mk("God", 0, 1)])
        side, enemy = fight.sides
        for name in ("A", "B"):
            next(f for f in side.fighters if f.name == name).health = 0
            fight._resolve_deaths(side, enemy)
        self.assertEqual([f.name for f in side.fighters].count("God"), 1)
        next(f for f in side.fighters if f.name == "C").health = 0   # god is out: not counted
        fight._resolve_deaths(side, enemy)
        next(f for f in side.fighters if f.name == "God").health = 0
        fight._resolve_deaths(side, enemy)
        next(f for f in side.fighters if f.name == "D").health = 0   # count is 1 of 2: no god yet
        fight._resolve_deaths(side, enemy)
        self.assertNotIn("God", [f.name for f in side.fighters])

    def test_every_own_stat_has_a_fighter_field(self):
        """Catches: a stat added to OWN_STATS without the attribute that holds it."""
        groups = [set(V.OWN_STAT_FIELDS), set(V.HAND_TOTALS), set(V.HAND_HIGHEST), set(V.EVENT_STATS), set(V.TARGET_STATS),
                  set(V.GAIN_STATS), set(V.DEITY_STATS), set(V.OWN_STAT_TWICE), {V.EVENT_AMOUNT, V.LEFT_ATTACK}]
        self.assertEqual(set().union(*groups), set(V.OWN_STATS))
        self.assertEqual(sum(map(len, groups)), len(V.OWN_STATS))  # each stat read one way only
        f = make_fighter(mk("A", 1, 1))
        for name in V.OWN_STAT_FIELDS.values():
            self.assertTrue(hasattr(f, name), name)

    def test_dead_minion_gives_its_highest_stats(self):
        """Catches: a deathrattle giving the stats at death instead of the highest ones."""
        giver = mk("Giver", 2, 4, effects=[fx(V.DEATHRATTLE, V.BUFF, target=V.RANDOM_OTHER_FRIEND, attack=0, health=0,
                                              plus_stat={"attack": "max_attack", "health": "max_health"})])
        fight = battle([giver, mk("Taker", 1, 1)], [mk("Wall", 0, 50)])
        me = fight.sides[0].fighters[0]
        me.attack, me.health = 9, 8
        me.attack = 3
        fight.deal(None, me, 20)
        fight._resolve_deaths(*fight.sides)
        taker = fight.sides[0].fighters[0]
        self.assertEqual((taker.attack, taker.health), (10, 9))

    def test_destroy_then_exact_copy_returns_when_there_is_space(self):
        """Catches: no death (deathrattle missed), a copy with base stats, a copy in the wrong
        spot, or a copy squeezed onto a full board."""
        mark = fx(V.START_OF_COMBAT, V.DESTROY, target=V.SELF, **{V.RETURN_COPY: True})
        doomed = mk("Doomed", 1, 1, keywords=[V.TAUNT], effects=[
            mark, fx(V.DEATHRATTLE, V.SUMMON, minion="Tok", count=1)])
        fill = [mk(f"F{i}", 0, 5) for i in range(5)]
        fight = battle([fill[0], doomed, *fill[1:]], [mk("Wall", 0, 50)], extra=[mk("Tok", 0, 1)])
        fight.sides[0].fighters[1].attack = 9  # buffed before combat: the copy keeps it
        fight._start_of_combat()
        names = [str(f) for f in fight.sides[0].fighters]
        self.assertEqual(names[:3], ["F0 0/5", "Doomed 9/1", "Tok 0/1"])
        self.assertIn(V.TAUNT, fight.sides[0].fighters[1].keywords)
        # Board full: nothing comes back until something dies.
        fight = battle([fill[0], doomed, *fill[1:], mk("F5", 0, 5), mk("F6", 0, 5)], [mk("Wall", 0, 50)],
                       extra=[mk("Tok", 0, 1)])
        fight.sides[0].fighters[1].effects  # noqa: the doomed one
        fight._start_of_combat()  # Doomed dies, Tok fills its spot: board full again
        self.assertNotIn("Doomed", [f.name for f in fight.sides[0].fighters])
        fight.sides[0].fighters[-1].health = 0
        fight._resolve_deaths(*fight.sides)
        self.assertIn("Doomed", [f.name for f in fight.sides[0].fighters])

    def test_destroy_without_return_is_final(self):
        """Catches: every destroyed minion coming back."""
        killer = mk("K", 0, 5, effects=[fx(V.START_OF_COMBAT, V.DESTROY, target=V.LEFTMOST_ENEMY)])
        fight = battle([killer], [mk("Foe", 0, 50), mk("Wall", 0, 50)])
        fight._start_of_combat()
        self.assertEqual([f.name for f in fight.sides[1].fighters], ["Wall"])

    def test_summon_first_dead_of_a_type_with_peak_stats(self):
        """Catches: the wrong dead (last instead of first, other types, a woken minion),
        or stats at death instead of the highest."""
        rule = PlayerCard("Rule", V.HIDDEN_RULE, [fx(V.AVENGE, V.SUMMON, avenge=9, minion="God", count=1,
                                                      counters={"attack": 2, "health": 3})])
        caller = mk("Caller", 0, 1, effects=[fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=2, type="Beast")])
        side_a = [mk("God", 1, 1, types=["Beast"]), mk("Cat", 2, 3, types=["Beast"]), mk("Rock", 1, 1),
                  mk("Dog", 1, 1, types=["Beast"]), mk("Pig", 1, 1, types=["Beast"]), caller, mk("Big", 0, 50)]
        fight = player_battle(side_a, [mk("Wall", 0, 50)], [rule])
        side = fight.sides[0]
        side.fighters[1].attack = 6  # Cat peaks at 6/3
        for name in ("God", "Cat", "Rock", "Dog", "Pig", "Caller"):
            next(f for f in side.fighters if f.name == name).health = 0
            fight._resolve_deaths(*fight.sides)
        self.assertEqual([str(f) for f in side.fighters], ["Cat 6/3", "Dog 1/1", "Big 0/50"])

    def test_validation_and_description(self):
        with self.assertRaisesRegex(DataError, "does not use 'return_copy'"):
            validate_effect(fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=1,
                               **{V.RETURN_COPY: True}))
        with self.assertRaisesRegex(DataError, "Summon count"):
            validate_effect(fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=0))
        with self.assertRaisesRegex(DataError, "Choose one"):
            validate_effect(fx(V.START_OF_COMBAT, V.DESTROY, target=V.SELF,
                               **{V.RETURN_COPY: True, V.RETURN_AFTER_LAST: True}))
        self.assertIn("after your last minion dies", describe_effect(
            fx(V.START_OF_COMBAT, V.DESTROY, target=V.LEFTMOST_FRIENDS, **{V.RETURN_AFTER_LAST: True})))
        self.assertIn("exact copy comes back", describe_effect(
            fx(V.START_OF_COMBAT, V.DESTROY, target=V.SELF, **{V.RETURN_COPY: True})))
        self.assertIn("first 2 friendly Beast minion(s)", describe_effect(
            fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=2, type="Beast")))



class HandTests(unittest.TestCase):
    """Minions in the hand: they never fight, but their stats and 'in your hand' effects count."""

    def test_hand_totals_as_numbers(self):
        """Catches: the hand's stats not summed, or the hand put on the board."""
        gainer = mk("Gainer", 1, 1, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=0,
                                                plus_stat={"attack": "hand_attack", "health": "hand_health"})])
        fight = battle([gainer], [mk("Wall", 0, 50)], extra=[mk("H", 1, 1)],
                       hand_a=[Slot("H", 2, 3), Slot("H", 4, 5)])
        fight._start_of_combat()
        self.assertEqual((fight.sides[0].fighters[0].attack, fight.sides[0].fighters[0].health), (7, 9))
        self.assertEqual(len(fight.sides[0].fighters), 1)  # the hand never joins the board

    def test_in_hand_trigger_fires_only_from_the_hand(self):
        """Catches: hand minions firing board triggers, or the hand trigger firing on the board;
        the copy not going to the right end or not keeping the hand minion's stats."""
        pocket_fx = [fx(V.IN_HAND_START, V.SUMMON, minion="Pocket", count=1, attack=0, health=0,
                       plus_stat={"attack": "attack", "health": "health"}),
                    fx(V.START_OF_COMBAT, V.DAMAGE, target=V.ALL_ENEMIES, amount=5)]
        pocket = mk("Pocket", 3, 3, effects=pocket_fx)
        fight = battle([mk("L", 1, 1), pocket], [mk("Wall", 0, 50)], extra=[pocket],
                       hand_a=[Slot("Pocket", 6, 7)])
        fight._start_of_combat()
        board = [(f.name, f.attack, f.health) for f in fight.sides[0].fighters]
        self.assertEqual(board, [("L", 1, 1), ("Pocket", 3, 3), ("Pocket", 6, 7)])
        self.assertEqual(fight.sides[1].fighters[0].health, 45)  # only the board Pocket's damage

    def test_summon_from_hand_picks_highest_attack_of_a_type(self):
        """Catches: wrong pick or type, ties not going leftmost, the hand emptied, the copy
        sharing a body with the hand minion, or the bonus missing from the hand minion."""
        fetcher = mk("Fetcher", 1, 5, effects=[fx(V.DEATHRATTLE, V.SUMMON_FROM_HAND, count=2,
                                                  pick="highest_attack", type="Murloc", attack=1, health=1)])
        extras = [mk("M", 1, 1, types=["Murloc"]), mk("N", 1, 1, types=["Murloc"]), mk("B", 9, 9)]
        fight = battle([fetcher], [mk("Wall", 0, 50)], extra=extras,
                       hand_a=[Slot("B", 20, 20), Slot("M", 5, 1), Slot("N", 8, 2), Slot("M", 5, 3)])
        side, enemy = fight.sides
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([(f.name, f.attack, f.health) for f in side.fighters], [("N", 9, 3), ("M", 6, 2)])
        self.assertEqual([(f.name, f.attack, f.health) for f in side.hand],
                         [("B", 20, 20), ("M", 6, 2), ("N", 9, 3), ("M", 5, 3)])
        side.fighters[0].health = -4
        self.assertEqual(side.hand[2].health, 3)

    def test_summon_from_hand_random_and_empty(self):
        """Catches: random picks outside the type, more copies than the hand holds, or a crash on no match."""
        caller = mk("Caller", 1, 5, effects=[fx(V.DEATHRATTLE, V.SUMMON_FROM_HAND, count=3, pick="random",
                                                type="Murloc")])
        extras = [mk("M", 1, 1, types=["Murloc"]), mk("B", 9, 9)]
        seen = set()
        for seed in SEEDS:
            fight = battle([caller], [mk("Wall", 0, 50)], seed=seed, extra=extras,
                           hand_a=[Slot("B"), Slot("M", 2, 2), Slot("M", 3, 3)])
            side, enemy = fight.sides
            side.fighters[0].health = 0
            fight._resolve_deaths(side, enemy)
            self.assertEqual(sorted(f.attack for f in side.fighters), [2, 3])
            seen.add(tuple(f.attack for f in side.fighters))
        self.assertEqual(seen, {(2, 3), (3, 2)})
        fight = battle([caller], [mk("Wall", 0, 50)], extra=extras, hand_a=[Slot("B")])
        side, enemy = fight.sides
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual(side.fighters, [])

    def test_summon_from_hand_validation(self):
        """Catches: a bad pick or count saved."""
        good = fx(V.DEATHRATTLE, V.SUMMON_FROM_HAND, count=1, pick="random")
        validate_effect(good)
        for bad in ({"pick": "best"}, {"count": 0}, {"attack": -1}):
            with self.assertRaises(DataError):
                validate_effect({**good, **bad})
        self.assertIn("random", describe_effect(good))


class EventPartsTests(unittest.TestCase):
    """Friend attacks/kills, shield blocks, excess summons, the killer, numbers from the event."""

    def first_attack(self, fight):
        side, enemy = fight.sides
        fight._take_turn(side, enemy)
        return side, enemy

    def test_friend_attacks_buffs_the_attacker_before_the_hit(self):
        """Catches: the buff landing after the hit, the type filter ignored, or the owner
        reacting to its own attack."""
        cheer = fx(V.FRIEND_ATTACKS, V.BUFF, target=V.EVENT_MINION, attack=3, health=1, event_type="Dragon")
        for kind, hit in (("Dragon", 5), ("Beast", 2)):
            fight = battle([mk("Hitter", 2, 5, types=[kind]), mk("Cheer", 0, 8, effects=[cheer], types=["Dragon"])],
                           [mk("Wall", 0, 50)])
            fight._first_side = lambda: fight.sides[0]
            side, enemy = self.first_attack(fight)
            self.assertEqual(enemy.fighters[0].health, 50 - hit, kind)

    def test_event_trigger_filter(self):
        """Catches: 'a friendly Rally minion attacks' firing for any attacker."""
        gems = fx(V.FRIEND_ATTACKS, V.BUFF, target=V.SELF, attack=1, health=0, event_trigger=V.RALLY)
        rally = fx(V.RALLY, V.BUFF, target=V.SELF, attack=0, health=0)
        for effects, gained in (([rally], 1), ([], 0)):
            watcher = mk("Watcher", 0, 8, effects=[gems])
            fight = battle([mk("Hitter", 2, 5, effects=effects), watcher], [mk("Wall", 0, 50)])
            side, enemy = self.first_attack(fight)
            self.assertEqual(side.fighters[1].attack, gained)
        with self.assertRaises(DataError):
            validate_effect({**gems, "trigger": V.START_OF_COMBAT})
        with self.assertRaises(DataError):
            validate_effect({**gems, "event_trigger": "no_such"})
        self.assertIn("Rally", describe_effect(gems))

    def test_friend_kills_and_excess_damage_next_to_the_dead(self):
        """Catches: no 'friend kills' event, the excess amount wrong, or nothing to hit
        because the killed minion is already gone."""
        praise = fx(V.FRIEND_KILLS, V.BUFF, target=V.EVENT_MINION, attack=1, health=0)
        spill = fx(V.KILLS, V.DAMAGE, target=V.RANDOM_EVENT_NEIGHBOUR, amount=0, plus_stat={"amount": V.EVENT_AMOUNT})
        hurt = set()
        for seed in SEEDS:
            fight = battle([mk("Burner", 6, 10, effects=[spill]), mk("Cheerer", 0, 9, effects=[praise])],
                           [mk("L", 0, 9), mk("T", 0, 1, keywords=[V.TAUNT]), mk("R", 0, 9)], seed=seed)
            side, enemy = self.first_attack(fight)
            self.assertEqual(side.fighters[0].attack, 7)
            healths = [f.health for f in enemy.fighters]
            self.assertEqual(sorted(healths), [4, 9])
            hurt.add(healths.index(4))
        self.assertEqual(hurt, {0, 1})

    def test_shield_block_gives_the_blocked_amount(self):
        """Catches: the blocked amount lost, or a minion's own shield not counting."""
        gain = fx(V.SHIELD_BLOCKS, V.BUFF, target=V.SELF, attack=0, health=0, plus_stat={"attack": V.EVENT_AMOUNT})
        fight = battle([mk("Light", 1, 10, keywords=[V.DIVINE_SHIELD], effects=[gain]),
                        mk("Ward", 0, 5, keywords=[V.DIVINE_SHIELD])], [mk("Wall", 0, 50)])
        light, ward = fight.sides[0].fighters
        fight.deal(None, ward, 7)
        fight.deal(None, light, 4)
        fight._drain()
        self.assertEqual((light.attack, light.health, ward.health), (12, 10, 5))

    def test_excess_summon_fires_once_per_summoning_effect_or_per_minion_when_marked(self):
        """Catches: the event missing, fired per minion left out instead of once per summoning effect
        (log: 39 two-minion summons with no room set the card off 39-40 times), "each_excess" not
        firing per minion, or "event_type" not seeing the minion that did not fit."""
        once = fx(V.EXCESS_SUMMON, V.BUFF, target=V.SELF, attack=2, health=0)
        each = fx(V.EXCESS_SUMMON, V.BUFF, target=V.SELF, attack=2, health=0, each_excess=True)
        typed = fx(V.EXCESS_SUMMON, V.BUFF, target=V.SELF, attack=2, health=0, event_type="Undead")
        other = fx(V.EXCESS_SUMMON, V.BUFF, target=V.SELF, attack=2, health=0, event_type="Beast")
        for effect in (once, each, typed, other):
            validate_effect(effect)
        maker = mk("Maker", 0, 5, effects=[fx(V.START_OF_COMBAT, V.SUMMON, minion="Tok", count=4)])
        fight = battle([maker] + [mk(f"W{i}", 1, 1, effects=[e]) for i, e in enumerate((once, each, typed, other))]
                       + [mk("F", 1, 1)], [mk("Wall", 0, 50)], extra=[mk("Tok", 1, 1, types=["Undead"])])
        fight._start_of_combat()
        side = fight.sides[0]
        self.assertEqual(len(side.fighters), V.BOARD_SIZE)  # 4 summoned, 1 fit: 3 left out
        self.assertEqual([f.attack for f in side.fighters[2:6]], [1 + 2, 1 + 3 * 2, 1 + 2, 1])
        with self.assertRaisesRegex(DataError, "each"):
            validate_effect(fx(V.FRIEND_SUMMONED, V.BUFF, target=V.SELF, attack=1, health=0, each_excess=True))

    def test_killer_target(self):
        """Catches: the killer not remembered, or an effect kill blamed on a minion."""
        grudge = fx(V.DEATHRATTLE, V.DESTROY, target=V.KILLER)
        fight = battle([mk("Hitter", 5, 5)], [mk("Grudge", 0, 1, effects=[grudge], keywords=[V.TAUNT]),
                                              mk("Other", 0, 9)])
        fight._first_side = lambda: fight.sides[0]
        side, enemy = self.first_attack(fight)
        self.assertEqual(side.fighters, [])
        fight = battle([mk("Hitter", 5, 5)], [mk("Grudge", 0, 1, effects=[grudge])])
        side, enemy = fight.sides
        fight.deal(None, enemy.fighters[0], 3)
        fight._resolve_deaths(side, enemy)
        self.assertEqual(len(side.fighters), 1)

    def test_numbers_from_the_event_and_the_left(self):
        """Catches: the summoned minion's stats not read (doubling), or the left neighbour's attack not read."""
        double = fx(V.FRIEND_SUMMONED, V.BUFF, target=V.EVENT_MINION, attack=0, health=0,
                    plus_stat={"attack": "event_attack", "health": "event_health"})
        admire = fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=0, plus_stat={"attack": V.LEFT_ATTACK})
        maker = mk("Maker", 0, 5, effects=[fx(V.START_OF_COMBAT, V.SUMMON, minion="Tok", count=1)])
        fight = battle([mk("Big", 7, 1), mk("Admirer", 1, 1, effects=[admire]), maker, mk("Doubler", 0, 5, effects=[double])],
                       [mk("Wall", 0, 50)], extra=[mk("Tok", 3, 2)])
        fight._start_of_combat()
        names = {f.name: (f.attack, f.health) for f in fight.sides[0].fighters}
        self.assertEqual((names["Tok"], names["Admirer"]), ((6, 4), (8, 1)))

    def test_one_of_each_type(self):
        """Catches: a minion picked twice, or a type left out while a minion of it is free."""
        give = fx(V.START_OF_COMBAT, V.BUFF, target=V.ONE_OF_EACH_TYPE, attack=1, health=0)
        for seed in SEEDS:
            board = [mk("Giver", 0, 5, effects=[give]), mk("B1", 0, 1, types=["Beast"]), mk("B2", 0, 1, types=["Beast"]),
                     mk("Both", 0, 1, types=["Beast", "Mech"]), mk("D", 0, 1, types=["Dragon"])]
            fight = battle(board, [mk("Wall", 0, 50)], seed=seed)
            fight._start_of_combat()
            gained = [f.name for f in fight.sides[0].fighters if f.attack == 1]
            self.assertEqual(len(gained), 3, gained)
            self.assertIn("D", gained)


if __name__ == "__main__":
    unittest.main()


class GameBonusTests(unittest.TestCase):
    """'This game' bonuses for a type or minion name: now, in the hand, and for later summons."""

    def grant(self, **fields):
        return fx(V.DEATHRATTLE, V.GAME_BUFF, group="Beast", attack=5, health=5, **fields)

    def test_bonus_reaches_board_hand_and_later_summons(self):
        """Catches: the hand left out, other types buffed, or a minion summoned
        afterwards not getting the bonus."""
        pup = mk("Pup", 1, 1, types=["Beast"])
        later = fx(V.DEATHRATTLE, V.SUMMON, minion="Pup", count=1)
        fight = battle([mk("Wolf", 0, 1, effects=[self.grant()], types=["Beast"]),
                        mk("Den", 0, 1, effects=[later]), mk("Pal", 1, 9, types=["Beast"]),
                        mk("Bot", 1, 9, types=["Mech"])],
                       [mk("Foe", 0, 9)], extra=[pup], hand_a=[Slot("Pup")])
        side, enemy = fight.sides
        side.fighters[0].health = side.fighters[1].health = 0
        fight._resolve_deaths(side, enemy)
        stats = [(f.name, f.attack, f.health) for f in side.fighters]
        self.assertIn(("Pal", 6, 14), stats)
        self.assertIn(("Bot", 1, 9), stats)
        self.assertIn(("Pup", 6, 6), stats)          # summoned after the bonus
        self.assertEqual((side.hand[0].attack, side.hand[0].health), (6, 6))
        self.assertEqual(side.game_bonus, {"Beast": [5, 5]})

    def test_the_form_offers_every_minion_for_a_bonus_only(self):
        """Catches: "every minion" missing from the bonus list (an effect that has it would be saved back
        as the first type), listed twice, or put among the minion names."""
        from autobattle.gui.effect_editor import bonus_groups   # no window is opened
        self.assertEqual(bonus_groups(["Beast", "Mech"], ["Beast", "Mech", "Pup"]),
                         ["Beast", "Mech", V.EVERY_MINION, "Pup"])
        self.assertIn("all your minions +1/+0", describe_effect(
            fx(V.START_OF_COMBAT, V.GAME_BUFF, group=V.EVERY_MINION, attack=1, health=0)))

    def test_bonus_so_far_only_reaches_newcomers_and_reborn(self):
        """Catches: a bonus from earlier turns added again to minions whose logged
        stats already include it, or a reborn minion coming back without it."""
        so_far = PlayerCard("Blessing", "player_enchantment", [fx(
            V.GAME_SO_FAR, V.GAME_BUFF, group="Beast", attack=0, health=0,
            counters={"attack": 1, "health": 2}, pool_only=True)])
        back = mk("Back", 2, 2, keywords=[V.REBORN], types=["Beast"])
        fight = player_battle([back, mk("Pal", 3, 3, types=["Beast"])], [mk("Foe", 0, 9)],
                              cards_a=[so_far], values=[4, 7])
        side, enemy = fight.sides
        self.assertEqual([(f.attack, f.health) for f in side.fighters], [(2, 2), (3, 3)])
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual((side.fighters[0].attack, side.fighters[0].health), (6, 8))  # 2/1 reborn +4/+7

    def test_every_minion_group_outlasts_its_owner(self):
        """Catches: "all your minions" missing a minion with no type or of another type,
        or a minion summoned after the giver died not getting the bonus."""
        give = fx(V.START_OF_COMBAT, V.GAME_BUFF, group=V.EVERY_MINION, attack=1, health=0)
        later = fx(V.DEATHRATTLE, V.SUMMON, minion="Scrap", count=1)
        fight = battle([mk("Giver", 1, 1, effects=[give], types=["Beast"]), mk("Plain", 3, 3),
                        mk("Den", 0, 1, effects=[later], types=["Mech"])],
                       [mk("Foe", 0, 9)], extra=[mk("Scrap", 1, 1)])
        side, enemy = fight.sides
        fight._start_of_combat()
        self.assertEqual([f.attack for f in side.fighters], [2, 4, 1])
        for dying in (0, 1):   # the giver first, then the one that summons
            side.fighters[dying].health = 0
            fight._resolve_deaths(side, enemy)
        self.assertEqual([(f.name, f.attack) for f in side.fighters], [("Plain", 4), ("Scrap", 2)])
        self.assertEqual(enemy.fighters[0].attack, 0)

    def test_copies_keep_their_own_stats(self):
        """Catches: a copy (not made from the card) getting the bonus a second time."""
        revive = fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=1)
        fight = battle([mk("Pal", 4, 4, types=["Beast"]), mk("Raiser", 0, 1, effects=[revive])],
                       [mk("Foe", 0, 9)])
        side, enemy = fight.sides
        side.game_bonus["Beast"] = [5, 5]
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([(f.name, f.attack) for f in side.fighters], [("Pal", 4)])

    def test_count_by_name_with_golden_copy(self):
        """Catches: a name group missing the golden copy, the 'summoned' trigger not
        firing, or 'another <name> is summoned' counting other minions."""
        grow = fx(V.FRIEND_SUMMONED, V.BUFF, target=V.SELF, attack=3, health=2, event_type="Cog")
        count = fx(V.SUMMONED, V.GAME_BUFF, group="Cog", attack=3, health=2, pool_only=True)
        cog = mk("Cog", 3, 4, effects=[grow, count], types=["Mech"])
        gold = mk("Cog" + V.GOLDEN_SUFFIX, 6, 8, effects=[grow, count], types=["Mech"])
        maker = fx(V.DEATHRATTLE, V.SUMMON, minion="Cog", count=2)
        fight = battle([gold, mk("Maker", 0, 1, effects=[maker]), mk("Bot", 1, 1, types=["Mech"])],
                       [mk("Foe", 0, 9)], extra=[cog])
        side, enemy = fight.sides
        side.game_bonus["Cog"] = [3, 2]  # one summoned in earlier turns
        side.fighters[1].health = 0
        fight._resolve_deaths(side, enemy)
        stats = [(f.name, f.attack, f.health) for f in side.fighters]
        # First new Cog: 3/4 + 3/2 so far, then +3/+2 when the second arrives;
        # the second: 3/4 + 6/4 (two summoned before it).
        self.assertEqual([s for s in stats if s[0] == "Cog"], [("Cog", 9, 8), ("Cog", 9, 8)])
        self.assertIn(("Cog" + V.GOLDEN_SUFFIX, 12, 12), stats)  # +3/+2 for each new one
        self.assertIn(("Bot", 1, 1), stats)
        self.assertEqual(side.game_bonus["Cog"], [9, 6])
        # A golden Cog also gets a "your Cogs" bonus.
        fight.sides[0].game_bonus["Cog"] = [1, 1]
        fresh = make_fighter(gold)
        fresh.fresh = True
        fight.summon_into(side, enemy, 0, [fresh])
        self.assertEqual((fresh.attack, fresh.health), (7, 9))

    def test_rules_and_description(self):
        """Catches: pool_only allowed on other actions, a bonus with no group, or a
        minion form offering the player-only trigger."""
        with self.assertRaises(DataError):
            validate_effect(fx(V.DEATHRATTLE, V.BUFF, target=V.SELF, attack=1, health=1, pool_only=True))
        with self.assertRaises(DataError):
            validate_effect(fx(V.DEATHRATTLE, V.GAME_BUFF, group=" ", attack=1, health=1))
        validate_effect(self.grant(pool_only=True))
        self.assertIn("Beast +5/+5 this game", describe_effect(self.grant()))
        self.assertTrue(set(V.PLAYER_ONLY_TRIGGERS) <= set(V.PLAYER_TRIGGERS))

    def test_avenge_count_from_counter(self):
        """Catches: a mission's 'X left' ignored (fires after avenge X instead), or a
        missing/zero counter not falling back to avenge X."""
        mission = fx(V.AVENGE, V.GAME_BUFF, avenge=5, group="Undead", attack=10, health=0,
                     limit=1, avenge_counter=1)
        for values, deaths_to_fire in (([2], 2), ([], 5), ([0], 5)):
            fodder = [mk(f"F{i}", 0, 1) for i in range(5)]
            minions = {m.name: m for m in [*fodder, mk("Keeper", 1, 9, effects=[mission], types=["Undead"]),
                                           mk("Foe", 0, 9)]}
            warband_a = Warband("A", 1, [Slot("Keeper", values=values)] + [Slot(m.name) for m in fodder])
            fight = Battle(minions, warband_a, Warband("B", 1, [Slot("Foe")]), rng=random.Random(0))
            side, enemy = fight.sides
            fired_at = None
            for n in range(1, 6):
                side.fighters[1].health = 0
                fight._resolve_deaths(side, enemy)
                if fired_at is None and side.fighters[0].attack == 11:
                    fired_at = n
            self.assertEqual(fired_at, deaths_to_fire, values)
        with self.assertRaises(DataError):
            validate_effect({**mission, "trigger": V.DEATHRATTLE})
        self.assertIn("counter 1 left", describe_effect(mission))


class DeathrattleControlTests(unittest.TestCase):
    """Setting off friends' deathrattles, giving effects, gaining a dead friend's deathrattle."""

    pup = mk("Pup", 1, 1)
    drop = fx(V.DEATHRATTLE, V.SUMMON, minion="Pup", count=1)

    def test_leftmost_other_deathrattle_twice_and_summons_to_its_right(self):
        """Catches: the owner's own deathrattle picked, a minion without one picked,
        'twice' ignored, the target removed, or summons put in the wrong place."""
        caller = fx(V.START_OF_COMBAT, V.TRIGGER_DEATHRATTLES, target=V.LEFTMOST_DEATHRATTLE_FRIEND, times=2)
        fight = battle([mk("Caller", 1, 5, effects=[caller, self.drop]), mk("Plain", 1, 5),
                        mk("Dropper", 1, 5, effects=[self.drop]), mk("Last", 1, 5, effects=[self.drop])],
                       [mk("Foe", 0, 9)], extra=[self.pup])
        side, enemy = fight.sides
        fight._start_of_combat()
        self.assertEqual([f.name for f in side.fighters], ["Caller", "Plain", "Dropper", "Pup", "Pup", "Last"])
        # The rightmost one: the last with a deathrattle, past one without.
        right = fx(V.START_OF_COMBAT, V.TRIGGER_DEATHRATTLES, target=V.RIGHTMOST_DEATHRATTLE_FRIEND)
        fight = battle([mk("Caller", 1, 5, effects=[right]), mk("A", 1, 5, effects=[self.drop]),
                        mk("B", 1, 5, effects=[self.drop]), mk("Plain", 1, 5)],
                       [mk("Foe", 0, 9)], extra=[self.pup])
        fight._start_of_combat()
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["Caller", "A", "B", "Pup", "Plain"])

    def test_a_dying_minion_sets_off_a_neighbours_deathrattle(self):
        """Catches: the random neighbour picked again for each extra run (log: every repeat of one
        death set off the same neighbour, 7 of 7 deaths), a neighbour without a deathrattle or a
        copy of the owner's own card picked, the neighbours of a dead owner lost, or the golden
        "both neighbours" version doing only one."""
        drop_l = fx(V.DEATHRATTLE, V.SUMMON, minion="LPup", count=1)
        drop_r = fx(V.DEATHRATTLE, V.SUMMON, minion="RPup", count=1)
        echo = fx(V.DEATHRATTLE, V.TRIGGER_DEATHRATTLES, target=V.RANDOM_ADJACENT_DEATHRATTLE_FRIEND)
        both = fx(V.DEATHRATTLE, V.TRIGGER_DEATHRATTLES, target=V.ADJACENT_DEATHRATTLE_FRIENDS)
        extra = fx(V.ALWAYS, V.EXTRA_DEATHRATTLES, count=1)   # every deathrattle runs twice
        for effect in (echo, both):
            validate_effect(effect)
        pups = [mk("LPup", 1, 1), mk("RPup", 1, 1)]

        def die(owner, left, right, horn=True):
            fight = battle([left, owner, right] + [mk("Horn", 0, 9, effects=[extra])] * horn, [mk("Foe", 0, 9)],
                           extra=pups, seed=seed)
            side, enemy = fight.sides
            side.fighters[1].health = 0
            fight._resolve_deaths(side, enemy)
            return [f.name for f in side.fighters if f.name.endswith("Pup")]

        picked = set()
        for seed in range(8):
            made = die(mk("Echo", 1, 1, effects=[echo]), mk("L", 1, 5, effects=[drop_l]),
                       mk("R", 1, 5, effects=[drop_r]))
            self.assertEqual(len(made), 4)   # 2 runs, each sets off the picked one twice
            self.assertEqual(len(set(made)), 1, made)   # the same neighbour every run
            picked |= set(made)
        self.assertEqual(picked, {"LPup", "RPup"})   # random between the two
        for seed in range(4):
            self.assertEqual(die(mk("Echo", 1, 1, effects=[echo]), mk("Plain", 1, 5),
                                 mk("R", 1, 5, effects=[drop_r])), ["RPup"] * 4)
            self.assertEqual(die(mk("Echo", 1, 1, effects=[echo]), mk("Echo" + V.GOLDEN_SUFFIX, 1, 5,
                                                                      effects=[drop_l]),
                                 mk("R", 1, 5, effects=[drop_r])), ["RPup"] * 4)
        self.assertEqual(sorted(die(mk("Both", 1, 1, effects=[both]), mk("L", 1, 5, effects=[drop_l]),
                                    mk("R", 1, 5, effects=[drop_r]), horn=False)), ["LPup", "RPup"])

    def test_all_and_self(self):
        """Catches: 'all friendly deathrattles' skipping some, or 'this minion's' doing others."""
        everyone = fx(V.START_OF_COMBAT, V.TRIGGER_DEATHRATTLES, target=V.ALL_FRIENDS)
        fight = battle([mk("Horn", 1, 5, effects=[everyone]), mk("A", 1, 5, effects=[self.drop]),
                        mk("B", 1, 5, effects=[self.drop])], [mk("Foe", 0, 9)], extra=[self.pup])
        fight._start_of_combat()
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["Horn", "A", "Pup", "B", "Pup"])
        own = fx(V.START_OF_COMBAT, V.TRIGGER_DEATHRATTLES, target=V.SELF)
        fight = battle([mk("Jaw", 1, 5, effects=[own, self.drop]), mk("B", 1, 5, effects=[self.drop])],
                       [mk("Foe", 0, 9)], extra=[self.pup])
        fight._start_of_combat()
        self.assertEqual([f.name for f in fight.sides[0].fighters], ["Jaw", "Pup", "B"])

    def test_grant_gives_a_working_deathrattle_lost_on_reborn(self):
        """Catches: the given effect not working, going to the wrong type, or a
        reborn copy keeping it."""
        give = fx(V.START_OF_COMBAT, V.GRANT, target=V.OTHER_FRIENDS, type="Undead", effect=self.drop)
        validate_effect(give)
        fight = battle([mk("Giver", 1, 5, effects=[give]),
                        mk("Ghoul", 1, 1, types=["Undead"], keywords=[V.REBORN]), mk("Bot", 1, 1, types=["Mech"])],
                       [mk("Foe", 0, 9)], extra=[self.pup])
        side, enemy = fight.sides
        fight._start_of_combat()
        side.fighters[1].health = side.fighters[2].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([f.name for f in side.fighters], ["Giver", "Pup", "Ghoul"])
        self.assertEqual(side.fighters[2].attached_effects, [])  # the reborn copy

    def test_gain_a_dead_friends_deathrattle(self):
        """Catches: nothing gained, or a non-deathrattle effect gained too."""
        learn = fx(V.FRIEND_DIES, V.GAIN_DEATHRATTLES)
        other = fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=0)
        fight = battle([mk("Fish", 1, 1, effects=[learn]), mk("Dropper", 1, 1, effects=[self.drop, other])],
                       [mk("Foe", 0, 9)], extra=[self.pup])
        side, enemy = fight.sides
        side.fighters[1].health = 0
        fight._resolve_deaths(side, enemy)
        fish = side.fighters[0]
        self.assertEqual([e["action"] for e, _ in fish.attached_effects], [V.SUMMON])
        fish.health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([f.name for f in side.fighters], ["Pup", "Pup"])

    def test_rules_and_description(self):
        """Catches: a grant without an effect, a grant inside a grant, or a broken
        given effect accepted."""
        give = fx(V.DEATHRATTLE, V.GRANT, target=V.RANDOM_OTHER_FRIEND, effect=self.drop)
        validate_effect(give)
        self.assertIn('"Deathrattle: summon 1 x Pup"', describe_effect(give))
        for bad in ({**give, "effect": None}, {**give, "effect": give},
                    {**give, "effect": {**self.drop, "count": 0}}):
            with self.assertRaises(DataError):
                validate_effect(bad)
        validate_effect(fx(V.FRIEND_DIES, V.GAIN_DEATHRATTLES))


class ExtraDeathrattleTests(unittest.TestCase):
    """'Your deathrattles trigger an extra time' (an always-on rule)."""

    pup = mk("Pup", 1, 1)
    drop = fx(V.DEATHRATTLE, V.SUMMON, minion="Pup", count=1)

    def run_death(self, extras, set_off=False):
        friends = [mk(f"Echo{i}", 1, 5, effects=[fx(V.ALWAYS, V.EXTRA_DEATHRATTLES, count=n)])
                   for i, n in enumerate(extras)]
        fight = battle([mk("Dropper", 1, 1, effects=[self.drop]), *friends], [mk("Foe", 0, 9)], extra=[self.pup])
        side, enemy = fight.sides
        if set_off:
            fight.run_deathrattles(side.fighters[0], side)
        else:
            side.fighters[0].health = 0
            fight._resolve_deaths(side, enemy)
        return [f.name for f in side.fighters].count("Pup")

    def test_extra_runs_on_death_and_when_set_off(self):
        """Catches: no extra run, extras added up instead of the biggest, or a
        set-off deathrattle not repeated."""
        self.assertEqual(self.run_death([]), 1)
        self.assertEqual(self.run_death([1]), 2)
        self.assertEqual(self.run_death([1, 2]), 3)
        self.assertEqual(self.run_death([1], set_off=True), 2)
        # An extra-deathrattle minion dying at the same time no longer counts.
        fight = battle([mk("Dropper", 1, 1, effects=[self.drop]),
                        mk("Echo", 1, 5, effects=[fx(V.ALWAYS, V.EXTRA_DEATHRATTLES, count=1)])],
                       [mk("Foe", 0, 9)], extra=[self.pup])
        side, enemy = fight.sides
        side.fighters[0].health = side.fighters[1].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([f.name for f in side.fighters], ["Pup"])

    def test_rule_only_with_its_trigger(self):
        """Catches: an always-on rule saved with a trigger that would run it, or the reverse."""
        validate_effect(fx(V.ALWAYS, V.EXTRA_DEATHRATTLES, count=2))
        self.assertEqual(describe_effect(fx(V.ALWAYS, V.EXTRA_DEATHRATTLES, count=1)),
                         "While this is on the board (always on): your deathrattles trigger 1 extra time")
        for bad in (fx(V.DEATHRATTLE, V.EXTRA_DEATHRATTLES, count=1), fx(V.ALWAYS, V.SUMMON, minion="Pup", count=1),
                    fx(V.ALWAYS, V.EXTRA_DEATHRATTLES, count=0)):
            with self.assertRaises(DataError):
                validate_effect(bad)


class SpellTests(unittest.TestCase):
    """Tavern spells cast in combat, and spells played before it."""

    def test_tavern_spell_buff_adds_the_players_spell_bonus(self):
        """Catches: the bonus missing, given to a buff that is not a spell,
        or taken from the other player's side."""
        ring = fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS, attack=1, health=1, tavern_spell=True, times=2)
        plain = fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=0)
        fight = battle([mk("Caster", 1, 1, effects=[ring]), mk("Other", 1, 1, effects=[plain])],
                       [mk("Foe", 0, 9)])
        side, enemy = fight.sides
        side.spell_attack, side.spell_health = 2, 1
        enemy.spell_attack = 50
        fight._start_of_combat()
        self.assertEqual([(f.attack, f.health) for f in side.fighters], [(7, 5), (8, 5)])

    def test_double_attack_and_set_health(self):
        """Catches: doubling by the owner's attack instead of the target's,
        or 'set health' leaving damage or a different max health."""
        double = fx(V.START_OF_COMBAT, V.BUFF, target=V.LEFTMOST_FRIEND, attack=0, health=0,
                    plus_stat={"attack": "target_attack"})
        squash = fx(V.START_OF_COMBAT, V.SET_HEALTH, target=V.RANDOM_ENEMY, amount=1)
        fight = battle([mk("Big", 6, 3), mk("Caster", 1, 1, effects=[double, squash])], [mk("Foe", 2, 9)])
        side, enemy = fight.sides
        enemy.fighters[0].health, enemy.fighters[0].damage = 5, 4
        fight._start_of_combat()
        self.assertEqual((side.fighters[0].attack, side.fighters[1].attack), (12, 1))
        foe = enemy.fighters[0]
        self.assertEqual((foe.health, foe.damage), (1, 0))

    def test_rules(self):
        """Catches: a tavern-spell switch or target stat on something that is
        not +attack/+health, or a health of 0 accepted."""
        validate_effect(fx(V.START_OF_COMBAT, V.SET_HEALTH, target=V.RANDOM_ENEMY, amount=1))
        self.assertIn("tavern spell", describe_effect(fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1,
                                                         health=1, tavern_spell=True)))
        for bad in (fx(V.START_OF_COMBAT, V.SET_HEALTH, target=V.RANDOM_ENEMY, amount=0),
                    fx(V.START_OF_COMBAT, V.DAMAGE, target=V.RANDOM_ENEMY, amount=1, tavern_spell=True),
                    fx(V.START_OF_COMBAT, V.DAMAGE, target=V.RANDOM_ENEMY, amount=0,
                       plus_stat={"amount": "target_attack"})):
            with self.assertRaises(DataError):
                validate_effect(bad)


class RandomSummonTests(unittest.TestCase):
    """Random minions from the shop pool."""

    def library(self):
        dr = fx(V.DEATHRATTLE, V.BUFF, target=V.ALL_FRIENDS, attack=1, health=1)
        return [mk("DrBeast", 3, 3, types=["Beast"], effects=[dr]), mk("PlainBeast", 4, 4, types=["Beast"]),
                mk("DrBeast (golden)", 6, 6, types=["Beast"], effects=[dr]),
                replace(mk("Token", 1, 1, types=["Beast"], effects=[dr]), pool=False),
                mk("HighDr", 5, 5, tier=6, effects=[dr])]

    def summoned(self, effect, tier=3, seeds=range(40)):
        names = set()
        for seed in seeds:
            fight = battle([mk("Caster", 1, 1, effects=[effect])], [mk("Foe", 0, 9)], extra=self.library(),
                           seed=seed, tier_a=tier)
            fight._start_of_combat()
            names |= {f.name for f in fight.sides[0].fighters if f.name != "Caster"}
        return names

    def test_filters(self):
        """Catches: tokens, golden copies or the wrong tier/type picked, or
        the deathrattle filter ignored."""
        base = dict(count=2)
        self.assertEqual(self.summoned(fx(V.START_OF_COMBAT, V.SUMMON_RANDOM, with_deathrattle=True, **base)),
                         {"DrBeast", "HighDr"})
        self.assertEqual(self.summoned(fx(V.START_OF_COMBAT, V.SUMMON_RANDOM, type="Beast", **base)),
                         {"DrBeast", "PlainBeast"})
        self.assertEqual(self.summoned(fx(V.START_OF_COMBAT, V.SUMMON_RANDOM, own_tier=True, **base), tier=6),
                         {"HighDr"})
        self.assertEqual(self.summoned(fx(V.START_OF_COMBAT, V.SUMMON_RANDOM, own_tier=True, **base), tier=2),
                         set())  # nothing fits: nothing happens

    def test_count_and_rules(self):
        """Catches: the count ignored, or a filter allowed on another action."""
        fight = battle([mk("Caster", 1, 1, effects=[fx(V.START_OF_COMBAT, V.SUMMON_RANDOM, count=3)])],
                       [mk("Foe", 0, 9)], extra=self.library())
        fight._start_of_combat()
        self.assertEqual(len(fight.sides[0].fighters), 4)
        validate_effect(fx(V.DEATHRATTLE, V.SUMMON_RANDOM, count=2, with_deathrattle=True))
        self.assertIn("random", describe_effect(fx(V.DEATHRATTLE, V.SUMMON_RANDOM, count=2, own_tier=True)))
        for bad in (fx(V.DEATHRATTLE, V.SUMMON_RANDOM, count=0),
                    fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=1, with_deathrattle=True)):
            with self.assertRaises(DataError):
                validate_effect(bad)
        with self.assertRaises(DataError):
            validate_minion(replace(mk("X", 1, 1), pool="yes"), [])


class AttackNowTests(unittest.TestCase):
    """Minions that attack immediately, and counters that grow in combat."""

    def test_attack_now_is_an_extra_attack_left_first(self):
        """Catches: the right minion attacking first, the attack using up its
        turn (order moved), or a 0-attack minion attacking."""
        wing = PlayerCard("Wings", V.HERO_POWER, [
            fx(V.START_OF_COMBAT, V.BUFF, target=V.LEFT_AND_RIGHTMOST_FRIENDS, attack=2, health=1),
            fx(V.START_OF_COMBAT, V.ATTACK_NOW, target=V.LEFT_AND_RIGHTMOST_FRIENDS)])
        fight = player_battle([mk("L", 1, 5), mk("M", 1, 1), mk("R", 3, 5)], [mk("Foe", 0, 30)], [wing])
        fight._start_of_combat()
        side, enemy = fight.sides
        self.assertEqual([l.split(":")[1].split()[0] for l in fight.log if " attacks " in l], ["L", "R"])
        self.assertEqual(enemy.fighters[0].health, 30 - 3 - 5)
        self.assertEqual(side.next_idx, 0)  # L still attacks first in the normal order
        fight = player_battle([mk("L", 1, 5, keywords=[V.WINDFURY]), mk("R", 3, 5)], [mk("Foe", 0, 30)], [wing])
        fight._start_of_combat()
        self.assertEqual(fight.sides[1].fighters[0].health, 30 - 3 - 3 - 5)  # windfury: L swings twice
        fight = player_battle([mk("Zero", 0, 5)], [mk("Foe", 0, 30)], [wing])
        fight.sides[0].fighters[0].attack = -2  # the +2 brings it to 0: no attack
        fight._start_of_combat()
        self.assertEqual(attack_lines(fight), [])

    def test_summoned_minion_attacks_now(self):
        """Catches: the summon option ignored, or the newcomer not hitting."""
        egg = mk("Egg", 0, 1, effects=[fx(V.DEATHRATTLE, V.SUMMON, minion="Hatchling", count=1, attacks_now=True)])
        fight = battle([egg], [mk("Foe", 0, 30)], extra=[mk("Hatchling", 2, 2)])
        side, enemy = fight.sides
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual(enemy.fighters[0].health, 28)
        self.assertEqual([f.name for f in side.fighters], ["Hatchling"])

    def test_grow_counter_then_summon_with_it(self):
        """Catches: the growth missing, going to the wrong counter, or not
        reaching later effects that add the counter."""
        brood = PlayerCard("Brood", V.HERO_POWER, [
            fx(V.START_OF_COMBAT, V.GROW_COUNTER, counter=3, amount=2),
            fx(V.START_OF_COMBAT, V.SUMMON, minion="Hatchling", count=1, attack=1, health=1,
               counters={"attack": 3, "health": 3})])
        fight = player_battle([mk("A", 1, 1), mk("Hatchling", 1, 1)], [mk("Foe", 0, 30)], [brood], values=[9, 9, 4])
        fight._start_of_combat()
        hatchlings = [f for f in fight.sides[0].fighters if f.name == "Hatchling"]
        self.assertEqual((hatchlings[-1].attack, hatchlings[-1].health), (7, 7))
        self.assertEqual(fight.sides[0].players[0].values, [9, 9, 6])

    def test_rules(self):
        validate_effect(fx(V.AVENGE, V.GROW_COUNTER, counter=1, amount=1, avenge=4))
        validate_effect(fx(V.START_OF_COMBAT, V.ATTACK_NOW, target=V.LEFT_AND_RIGHTMOST_FRIENDS))
        validate_effect(fx(V.AVENGE, V.SUMMON, minion="Hatchling", count=1, avenge=4, attacks_now=True))
        self.assertIn("attack immediately", describe_effect(fx(V.START_OF_COMBAT, V.ATTACK_NOW, target=V.SELF)))
        for bad in (fx(V.START_OF_COMBAT, V.GROW_COUNTER, counter=4, amount=1),
                    fx(V.START_OF_COMBAT, V.GROW_COUNTER, counter=1, amount=0),
                    fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=1, attacks_now=True)):
            with self.assertRaises(DataError):
                validate_effect(bad)


class SweepFixTests(unittest.TestCase):
    """Problems found by the 2026-12-10 sweep."""

    def test_immediate_attack_skips_dead_enemies(self):
        """Catches: an attack made while deaths are handled hitting a minion
        that is dead but not yet removed (the attack wasted on a corpse)."""
        egg = mk("Egg", 0, 1, effects=[fx(V.DEATHRATTLE, V.SUMMON, minion="Hatchling", count=1, attacks_now=True)])
        for seed in range(10):
            fight = battle([egg], [mk("Dead", 1, 1), mk("Alive", 0, 30)], seed=seed, extra=[mk("Hatchling", 3, 3)])
            side, enemy = fight.sides
            side.fighters[0].health = enemy.fighters[0].health = 0
            fight._resolve_deaths(side, enemy)
            self.assertEqual(enemy.fighters[-1].health, 27, seed)
        fight = battle([mk("A", 3, 3)], [mk("Dead", 1, 1)])
        fight.sides[1].fighters[0].health = 0
        fight.attack_now(fight.sides[0].fighters[0], *fight.sides)  # nothing alive to hit: no attack
        self.assertEqual(attack_lines(fight), [])

    def test_attached_card_grows_its_own_counter(self):
        """Catches: an attached card's 'improve this' growing the host's
        counters instead of the ones its own effects read."""
        card = PlayerCard("Mag", V.ATTACHED, [
            fx(V.START_OF_COMBAT, V.GROW_COUNTER, counter=1, amount=3),
            fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=0, counters={"attack": 1})])
        warband_a = Warband("A", 1, [Slot("H", attached=[{"card": "c", "player_card": "Mag", "count": 1,
                                                          "values": [0]}])])
        fight = Battle({"H": mk("H", 1, 5)}, warband_a, Warband("B", 1, [Slot("H")]), rng=random.Random(0),
                       player_cards={"Mag": card})
        host = fight.sides[0].fighters[0]
        fight._start_of_combat()
        self.assertEqual(host.attack, 4)
        # A copy keeps its own counters: its growth leaves the original alone.
        copy = Battle.copy_fighter(host)
        fight._run_effect(card.effects[0], Moment(copy, fight.sides[0], fight.sides[1], 0, None,
                                                  copy.attached_effects[0][1]))
        self.assertEqual((host.attached_effects[0][1], copy.attached_effects[1][1]), ([3], [6]))

    def test_switches_refused_on_actions_that_ignore_them(self):
        """Catches: a switch or counter accepted on an action that returns
        early from the checks, then silently ignored in battle."""
        for bad in (fx(V.DEATHRATTLE, V.SUMMON_RANDOM, count=1, attacks_now=True),
                    fx(V.AVENGE, V.SUMMON_RANDOM, count=1, avenge=2, except_summoned=True),
                    fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=1, counters={"attack": 1}),
                    fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=1, tavern_spell=True),
                    fx(V.START_OF_COMBAT, V.CUSTOM, script="x", attacks_now=True)):
            with self.assertRaises(DataError, msg=str(bad)):
                validate_effect(bad)

    def test_custom_summons_get_this_games_bonus(self):
        """Catches: minions a custom effect summons missing this game's
        bonuses that built-in summons get."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "call.py").write_text("def run(ctx):\n    ctx.summon('Pup')\n")
            scripts = load_scripts([folder])
        caller = mk("Caller", 0, 5, effects=[fx(V.START_OF_COMBAT, V.CUSTOM, script="call")])
        fight = battle([caller], [mk("Foe", 0, 9)], extra=[mk("Pup", 1, 1, types=["Beast"])], scripts=scripts)
        fight.sides[0].game_bonus["Beast"] = [2, 2]
        fight._start_of_combat()
        self.assertEqual([(f.name, f.attack) for f in fight.sides[0].fighters], [("Caller", 0), ("Pup", 3)])


class CopyTests(unittest.TestCase):
    """Exact copies of minions, and the 'friendly minion is attacked' trigger."""

    def test_copy_of_highest_health_goes_right_of_it(self):
        """Catches: a copy missing its stats/keywords, placed at the end
        instead of beside its original, or a tie picking the wrong one."""
        power = PlayerCard("Copier", V.HERO_POWER, [
            fx(V.HAS_SPACE, V.SUMMON_COPY, target=V.HIGHEST_HEALTH_FRIEND)])
        fight = player_battle([mk("A", 1, 2), mk("Big", 5, 9, keywords=[V.TAUNT]), mk("Twin", 4, 9)],
                              [mk("Foe", 0, 30)], [power])
        side = fight.sides[0]
        side.fighters[1].attack = 7  # stats from this game, not the card's
        fight._start_of_combat()
        self.assertEqual([(f.name, f.attack, f.health) for f in side.fighters],
                         [("A", 1, 2), ("Big", 7, 9), ("Big", 7, 9), ("Twin", 4, 9)])
        self.assertIn(V.TAUNT, side.fighters[2].keywords)
        self.assertIsNot(side.fighters[2], side.fighters[1])
        self.assertIsNot(side.fighters[2].values, side.fighters[1].values)

    def test_secret_copies_the_attacked_minion_once(self):
        """Catches: the trigger not firing for a friend being attacked, the
        copy's fixed stats ignored, or a once-only secret firing again."""
        secret = PlayerCard("Pack", V.HIDDEN_RULE, [
            fx(V.FRIEND_ATTACKED, V.SUMMON_COPY, target=V.EVENT_MINION, attack=3, health=3, limit=1)])
        fight = player_battle([mk("Wall", 0, 50), mk("Right", 0, 50)], [mk("Hitter", 1, 99)], [secret])
        side, enemy = fight.sides
        fight._pick_target = lambda attacker, candidates: candidates[0]
        fight._attack(enemy.fighters[0], enemy, side)
        fight._attack(enemy.fighters[0], enemy, side)
        self.assertEqual([(f.name, f.attack, f.health) for f in side.fighters],
                         [("Wall", 0, 48), ("Wall", 3, 3), ("Right", 0, 50)])

    def test_rules(self):
        validate_effect(fx(V.FRIEND_ATTACKED, V.SUMMON_COPY, target=V.EVENT_MINION, attack=3, health=3))
        self.assertIn("copy of", describe_effect(fx(V.HAS_SPACE, V.SUMMON_COPY, target=V.HIGHEST_ATTACK_FRIEND)))
        with self.assertRaises(DataError):
            validate_effect(fx(V.HAS_SPACE, V.SUMMON_COPY, target=V.SELF, attack=0))


def run_action(fight, effect, moment):
    return ACTION_RUNNERS[effect["action"]](fight, effect, moment)


class HandPickTests(unittest.TestCase):
    """Hand minions read or summoned in combat (step 14)."""

    def battle_with_hand(self, hand, board=None):
        lib_minions = {m.name: m for m in hand + (board or [])}
        fight = player_battle(board or [mk("Me", 1, 5)], [mk("Foe", 0, 30)], [])
        fight.minions.update(lib_minions)
        side = fight.sides[0]
        side.hand = [fight.new_fighter(m) for m in hand]
        return fight, side

    def moment(self, fight, side):
        return Moment(side.fighters[0], side, fight.sides[1], len(side.fighters))

    def test_space_summon_that_did_not_fit_finishes_at_the_next_space(self):
        """Catches: the extra hand minion lost when only one fit, the same
        hand minion summoned twice, or the effect running again after it
        has placed all it owed."""
        board = [mk("Me", 1, 5, effects=[fx(V.HAS_SPACE, V.SUMMON_FROM_HAND, count=2, pick="highest_attack")])]
        board += [mk(f"F{i}", 1, 1) for i in range(V.BOARD_SIZE - 2)]
        fight, side = self.battle_with_hand([mk("Big", 9, 9), mk("Small", 2, 2), mk("Tiny", 1, 1)], board)
        enemy = fight.sides[1]
        fight._check_space(side, enemy)
        names = lambda: [f.name for f in side.fighters]
        self.assertEqual(names().count("Big"), 1)
        self.assertNotIn("Small", names())
        side.remove(side.fighters[-1])
        side.remove(side.fighters[-1])
        fight._check_space(side, enemy)
        self.assertEqual((names().count("Big"), names().count("Small"), names().count("Tiny")), (1, 1, 0))
        self.assertEqual(len(side.hand), 3)  # the hand cards stay
        side.remove(side.fighters[-1])
        side.hand = []
        fight._check_space(side, enemy)  # nothing left to pick: must not loop or owe
        self.assertEqual(side.fighters[0].waiting, {})

    def test_gain_attack_of_highest_attack_hand_minion(self):
        """Catches: the hand's total used instead of its single highest attack."""
        fight, side = self.battle_with_hand([mk("H1", 4, 1), mk("H2", 6, 1)])
        effect = fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=0,
                    plus_stat={"attack": "hand_max_attack"})
        validate_effect(effect)
        run_action(fight, effect, self.moment(fight, side))
        self.assertEqual(side.fighters[0].attack, 7)

    def test_summon_highest_health_from_hand_then_shield_it(self):
        """Catches: the highest-health pick reading attack, or the shield
        not reaching the summoned copy (previous targets)."""
        fight, side = self.battle_with_hand([mk("Tall", 1, 9), mk("Strong", 8, 2)])
        m = self.moment(fight, side)
        run_action(fight, fx(V.DEATHRATTLE, V.SUMMON_FROM_HAND, count=1, pick="highest_health"), m)
        run_action(fight, fx(V.DEATHRATTLE, V.GIVE_KEYWORD, target=V.PREVIOUS_TARGETS,
                             keyword=V.DIVINE_SHIELD), m)
        summoned = side.fighters[-1]
        self.assertEqual(summoned.name, "Tall")
        self.assertIn(V.DIVINE_SHIELD, summoned.keywords)
        self.assertEqual(len(side.hand), 2)  # the hand keeps it

    def test_get_random_then_summon_only_those(self):
        """Catches: 'summon the ones this got' taking other hand minions, or
        getting past a full hand."""
        fight, side = self.battle_with_hand([mk("Old", 9, 9, types=["Beast"])])  # stronger, not got
        fight.minions["Ghoul"] = mk("Ghoul", 2, 2, types=["Undead"])
        m = self.moment(fight, side)
        run_action(fight, fx(V.AVENGE, V.GET_RANDOM, count=1, type="Undead", avenge=4), m)
        self.assertEqual(len(side.hand), 2)
        run_action(fight, fx(V.DEATHRATTLE, V.SUMMON_FROM_HAND, count=1, pick=V.GOT_BY_THIS), m)
        self.assertEqual(side.fighters[-1].name, "Ghoul")
        side.hand = [fight.new_fighter(mk("X", 1, 1)) for _ in range(V.HAND_SIZE)]
        run_action(fight, fx(V.AVENGE, V.GET_RANDOM, count=1, avenge=4), m)
        self.assertEqual(len(side.hand), V.HAND_SIZE)

    def test_get_random_rules(self):
        """Catches: a get with no count limit check, or an unknown hand pick."""
        with self.assertRaises(DataError):
            validate_effect(fx(V.AVENGE, V.GET_RANDOM, count=0, avenge=4))
        with self.assertRaises(DataError):
            validate_effect(fx(V.DEATHRATTLE, V.SUMMON_FROM_HAND, count=1, pick="tallest"))
        self.assertIn("into your hand", describe_effect(fx(V.AVENGE, V.GET_RANDOM, count=2, avenge=4)))


class SpellBonusAndHandTests(unittest.TestCase):
    """Tavern spells that give more, cards that come to the hand, kills while attacked."""

    def test_a_raised_spell_bonus_reaches_later_spells_only_if_marked(self):
        """Catches: the bonus not raised during the fight, or added to bonuses that are no tavern spell."""
        more = fx(V.START_OF_COMBAT, V.SPELL_BONUS, attack=2, health=1)
        cast = fx(V.START_OF_COMBAT, V.GAME_BUFF, group="Beast", attack=2, health=2)
        for marked, expected in (({V.TAVERN_SPELL: True}, (5, 4)), ({}, (3, 3))):
            fight = battle([mk("Cat", 1, 1, types=["Beast"], effects=[more, {**cast, **marked}])], [mk("Wall", 0, 50)])
            fight._start_of_combat()
            cat = fight.sides[0].fighters[0]
            self.assertEqual((cat.attack, cat.health), expected)

    def test_each_card_to_the_hand_is_noticed_once_and_never_in_a_loop(self):
        """Catches: one run for several cards, a random minion not counted, a full hand counted,
        the enemy's cards counted, or a card got by this very trigger setting it off again."""
        watch = fx(V.CARD_TO_HAND, V.BUFF, target=V.SELF, attack=1, health=0)
        again = fx(V.CARD_TO_HAND, V.GET_CARDS, count=1)
        fight = battle([mk("Me", 0, 5, effects=[watch, again])], [mk("Foe", 0, 5, effects=[watch])],
                       extra=[mk("Pooled", 1, 1)])
        side, enemy = fight.sides
        moment = Moment(side.fighters[0], side, enemy, 1)
        run_action(fight, fx(V.DEATHRATTLE, V.GET_CARDS, count=2), moment)
        run_action(fight, fx(V.DEATHRATTLE, V.GET_RANDOM, count=1), moment)
        self.assertEqual((side.fighters[0].attack, enemy.fighters[0].attack, len(side.hand)), (3, 0, 1))
        side.hand = side.hand * V.HAND_SIZE
        run_action(fight, fx(V.DEATHRATTLE, V.GET_RANDOM, count=1), moment)
        self.assertEqual(side.fighters[0].attack, 3)

    def test_killing_the_attacker_buffs_the_leftmost_hand_minion(self):
        """Catches: a kill while attacked missed or also counted as an attack's kill, a killed
        defender still acting, or the wrong hand minion buffed."""
        gift = {"target": V.LEFTMOST_IN_HAND, "attack": 6, "health": 6}
        for health, expected in ((9, [7, 1]), (1, [1, 1])):   # with 1 health it dies in the same hit
            wall = mk("Wall", 5, health, effects=[fx(V.KILLS_ATTACKER, V.BUFF, **gift),
                                                  fx(V.KILLS, V.DAMAGE, target=V.ALL_ENEMIES, amount=1)])
            fight = battle([wall], [mk("Weak", 2, 2), mk("Other", 0, 9)])
            side, enemy = fight.sides
            side.hand = [fight.new_fighter(mk(n, 1, 1)) for n in ("First", "Second")]
            fight._attack(enemy.fighters[0], enemy, side)
            self.assertEqual([f.attack for f in side.hand], expected)
            self.assertEqual(enemy.fighters[0].health, 9)


class OneOffTests(unittest.TestCase):
    """Step 15: small rules for single cards."""

    def test_plain_copies_of_the_dead_use_card_stats(self):
        """Catches: 'plain copies' keeping the stats the minion died with."""
        fight = player_battle([mk("Bot", 2, 2, types=["Mech"]), mk("Me", 1, 9)], [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        side.fighters[0].attack = side.fighters[0].peak_attack = 20  # grown this combat
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        m = Moment(side.fighters[0], side, enemy, 1)
        run_action(fight, fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=2, type="Mech", plain=True), m)
        self.assertEqual([(f.name, f.attack) for f in side.fighters], [("Me", 1), ("Bot", 2)])
        run_action(fight, fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=1, type="Mech"), m)
        self.assertEqual(side.fighters[1].attack, 20)  # without plain: its highest attack (placed at 1)

    def test_gaining_a_bonus_keyword_tells_friends_once(self):
        """Catches: the trigger missing, or firing again for a keyword it already had."""
        watcher = mk("Djinn", 1, 1, effects=[fx(V.FRIEND_GAINS_KEYWORD, V.BUFF, target=V.SELF, attack=3, health=4)])
        fight = player_battle([watcher, mk("Pal", 1, 1)], [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        m = Moment(side.fighters[1], side, enemy, 2)
        shield = fx(V.START_OF_COMBAT, V.GIVE_KEYWORD, target=V.SELF, keyword=V.DIVINE_SHIELD)
        run_action(fight, shield, m)
        run_action(fight, shield, m)  # already has it: nothing gained
        self.assertEqual((side.fighters[0].attack, side.fighters[0].health), (4, 5))

    def test_gaining_attack_tells_friends_and_cannot_loop(self):
        """Catches: no trigger for buffs or gems, a gain of 0 / a health-only buff counted,
        an aura counted, a buff that sets itself off forever."""
        watcher = mk("Whelp", 1, 1, effects=[fx(V.FRIEND_GAINS_ATTACK, V.BUFF, target=V.EVENT_MINION, attack=0, health=3)])
        fight = player_battle([watcher, mk("Pal", 1, 1)], [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        m = Moment(side.fighters[1], side, enemy, 2)
        run_action(fight, fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=2, health=0), m)
        self.assertEqual([(f.attack, f.health) for f in side.fighters], [(1, 1), (3, 4)])
        run_action(fight, fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=5), m)  # no attack gained
        self.assertEqual(side.fighters[1].health, 9)
        side.gem_attack, side.gem_health = 1, 1
        run_action(fight, fx(V.START_OF_COMBAT, V.PLAY_GEM, target=V.SELF), m)  # gem gives attack
        self.assertEqual((side.fighters[1].attack, side.fighters[1].health), (4, 13))
        # Two minions that buff each other's Attack when Attack is gained: one reaction each, then it stops.
        a = mk("A", 1, 1, effects=[fx(V.FRIEND_GAINS_ATTACK, V.BUFF, target=V.ALL_FRIENDS, attack=1, health=0)])
        b = mk("B", 1, 1, effects=[fx(V.FRIEND_GAINS_ATTACK, V.BUFF, target=V.ALL_FRIENDS, attack=1, health=0)])
        loop = player_battle([a, b], [mk("Foe", 0, 30)], [])
        s2, e2 = loop.sides
        run_action(loop, fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=1, health=0),
                   Moment(s2.fighters[0], s2, e2, 1))
        self.assertEqual([f.attack for f in s2.fighters], [4, 3])

    def test_after_a_deathrattle_triggers(self):
        """Catches: the trigger not firing for deaths or for 'set off its
        deathrattle', or firing for a minion with no deathrattle."""
        fan = mk("Fan", 1, 50, effects=[fx(V.FRIEND_DEATHRATTLE, V.BUFF, target=V.SELF, attack=3, health=2)])
        rattle = mk("Rat", 1, 1, effects=[fx(V.DEATHRATTLE, V.DAMAGE, target=V.ALL_ENEMIES, amount=0)])
        fight = player_battle([fan, rattle, mk("Plain", 1, 1)], [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        fight.run_deathrattles(side.fighters[1], side)
        self.assertEqual(side.fighters[0].attack, 4)
        side.fighters[2].health = 0  # no deathrattle: nothing
        fight._resolve_deaths(side, enemy)
        self.assertEqual(side.fighters[0].attack, 4)
        side.fighters[1].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual(side.fighters[0].attack, 7)

    def test_copy_of_the_minion_this_destroyed(self):
        """Catches: a destroyed (dead) previous target skipped, or its copy
        coming back damaged/doomed."""
        salvager = mk("Salv", 1, 1, effects=[
            fx(V.START_OF_COMBAT, V.DESTROY, target=V.FRIEND_TO_LEFT),
            fx(V.DEATHRATTLE, V.SUMMON_COPY, target=V.PREVIOUS_TARGETS)])
        fight = player_battle([mk("Big", 9, 9, keywords=[V.TAUNT]), salvager], [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        side.fighters[0].attack = 12
        fight._start_of_combat()
        fight._resolve_deaths(side, enemy)
        self.assertEqual([f.name for f in side.fighters], ["Salv"])
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([(f.name, f.attack, f.health, f.alive) for f in side.fighters], [("Big", 12, 9, True)])
        self.assertIn(V.TAUNT, side.fighters[0].keywords)

    def test_copies_of_both_adjacent_minions_come_back_in_order(self):
        """Catches: only one neighbour destroyed or copied, or the copies in the wrong order."""
        salvager = mk("Salv", 1, 1, effects=[
            fx(V.START_OF_COMBAT, V.DESTROY, target=V.ADJACENT_FRIENDS),
            fx(V.DEATHRATTLE, V.SUMMON_COPY, target=V.PREVIOUS_TARGETS)])
        fight = player_battle([mk("L", 2, 2), salvager, mk("R", 3, 3)], [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        fight._start_of_combat()
        fight._resolve_deaths(side, enemy)
        self.assertEqual([f.name for f in side.fighters], ["Salv"])
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([str(f) for f in side.fighters], ["L 2/2", "R 3/3"])

    def test_three_leftmost_destroyed_and_back_only_after_the_last_dies(self):
        """Catches: the wrong minions destroyed (not the 3 leftmost), copies back at once
        while a minion is left, copies with base stats, or copies in the wrong places."""
        trinket = PlayerCard("Fermenter", V.TRINKET, [
            fx(V.START_OF_COMBAT, V.DESTROY, target=V.LEFTMOST_FRIENDS, **{V.RETURN_AFTER_LAST: True})])
        board = [mk("A", 1, 1), mk("B", 2, 2), mk("C", 3, 3), mk("D", 0, 9), mk("E", 0, 9)]
        fight = player_battle(board, [mk("Foe", 0, 30)], [trinket])
        side, enemy = fight.sides
        side.fighters[0].attack = 7  # buffed before combat: the copy keeps it
        fight._start_of_combat()
        fight._resolve_deaths(side, enemy)
        self.assertEqual([f.name for f in side.fighters], ["D", "E"])
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([f.name for f in side.fighters], ["E"])  # one is left: nothing back yet
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([str(f) for f in side.fighters], ["A 7/1", "B 2/2", "C 3/3"])

    def test_three_leftmost_on_a_short_board_come_straight_back(self):
        """Catches: copies never returning when the destroyed minions were the whole board."""
        trinket = PlayerCard("Fermenter", V.TRINKET, [
            fx(V.START_OF_COMBAT, V.DESTROY, target=V.LEFTMOST_FRIENDS, **{V.RETURN_AFTER_LAST: True})])
        fight = player_battle([mk("A", 1, 1), mk("B", 2, 2)], [mk("Foe", 0, 30)], [trinket])
        fight._start_of_combat()
        fight._resolve_deaths(*fight.sides)
        self.assertEqual([str(f) for f in fight.sides[0].fighters], ["A 1/1", "B 2/2"])


class BattlecryTests(unittest.TestCase):
    """Battlecries run in combat only when an effect sets them off."""

    def crier(self, name):
        return mk(name, 1, 1, effects=[fx(V.BATTLECRY, V.BUFF, target=V.SELF, attack=5, health=5)])

    def test_dying_minion_sets_off_its_neighbours_battlecries(self):
        """Catches: the neighbours of a dead minion not found, a far minion's
        battlecry run too, or a battlecry running with no one setting it off."""
        rylak = mk("Ry", 1, 1, effects=[fx(V.DEATHRATTLE, V.TRIGGER_BATTLECRIES, target=V.ADJACENT_FRIENDS)])
        fight = player_battle([self.crier("L"), rylak, self.crier("R"), self.crier("Far")],
                              [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        fight._start_of_combat()
        self.assertEqual([f.attack for f in side.fighters], [1, 1, 1, 1])  # not on their own
        side.fighters[1].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([(f.name, f.attack) for f in side.fighters], [("L", 6), ("R", 6), ("Far", 1)])

    def test_only_the_battlecry_runs(self):
        """Catches: setting off a battlecry also running the minion's deathrattle."""
        both = mk("Both", 1, 1, effects=[fx(V.BATTLECRY, V.BUFF, target=V.SELF, attack=5, health=0),
                                         fx(V.DEATHRATTLE, V.BUFF, target=V.SELF, attack=0, health=7)])
        fight = player_battle([both], [mk("Foe", 0, 30)], [])
        side = fight.sides[0]
        fight.run_battlecries(side.fighters[0], side)
        self.assertEqual((side.fighters[0].attack, side.fighters[0].health), (6, 1))

    def test_rules(self):
        validate_effect(fx(V.DEATHRATTLE, V.TRIGGER_BATTLECRIES, target=V.ADJACENT_FRIENDS))
        self.assertIn("battlecries", describe_effect(fx(V.DEATHRATTLE, V.TRIGGER_BATTLECRIES,
                                                         target=V.ADJACENT_FRIENDS)))


class SplitStatsTests(unittest.TestCase):
    def test_stats_split_point_by_point(self):
        """Catches: all the stats going to one minion, the owner losing its
        own, or the total handed out differing from the owner's stats."""
        god = mk("God", 6, 4, effects=[fx(V.SUMMONED, V.SPLIT_STATS, target=V.OTHER_FRIENDS)])
        fight = player_battle([mk("A", 0, 1), mk("B", 0, 1), mk("C", 0, 1)], [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        fight.summon_into(side, enemy, 3, [fight.new_fighter(god)])
        others = side.fighters[:3]
        self.assertEqual(sum(f.attack for f in others), 6)
        self.assertEqual(sum(f.health for f in others), 3 + 4)
        self.assertGreater(sum(1 for f in others if f.attack or f.health > 1), 1)  # seed 0: spread out
        self.assertEqual((side.fighters[3].attack, side.fighters[3].health), (6, 4))
        validate_effect(fx(V.SUMMONED, V.SPLIT_STATS, target=V.OTHER_FRIENDS))


    def test_attached_copy_brings_only_deathrattles(self):
        """Catches: a copied deathrattle not reaching the minion, or the
        copied minion's other effects coming along."""
        rat = mk("Rat", 1, 1, effects=[fx(V.DEATHRATTLE, V.DAMAGE, target=V.ALL_ENEMIES, amount=1),
                                       fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=9, health=0)])
        fight = player_battle([mk("Host", 1, 1)], [mk("Foe", 0, 30)], [])
        fight.minions["Rat"] = rat
        fighter = fight._from_slot(Slot("Host", attached=[{"card": "X", "count": 2, "values": [], "copies": "Rat"}]))
        self.assertEqual([e["trigger"] for e, _ in fighter.attached_effects], [V.DEATHRATTLE, V.DEATHRATTLE])


class SteerableRandomTests(unittest.TestCase):
    def test_effects_draw_random_only_through_the_hook(self):
        """Catches: an effect using battle.rng directly, which a replay of a
        logged combat could not steer to what the game did."""
        class NoRng:
            def __getattr__(self, name):
                raise AssertionError(f"rng.{name} used outside the choice hook")

        class Steered(Battle):
            def choose(self, options):
                return options[0]

            def choose_many(self, options, count):
                return options[:count]

            def distribute(self, points, options):
                return [points] + [0] * (len(options) - 1)

            def _first_side(self):
                return 0

            def _pick_target(self, attacker, candidates):
                return candidates[0]

        pool = mk("Pooled", 1, 1, types=["Beast"])
        busy = mk("Busy", 3, 3, types=["Beast"], effects=[
            fx(V.START_OF_COMBAT, V.BUFF, target=V.RANDOM_FRIEND, attack=1, health=1),
            fx(V.START_OF_COMBAT, V.BUFF, target=V.ONE_OF_EACH_TYPE, attack=1, health=1),
            fx(V.START_OF_COMBAT, V.GIVE_KEYWORD, target=V.SELF, keyword=V.RANDOM_BONUS_KEYWORD),
            fx(V.START_OF_COMBAT, V.SPLIT_STATS, target=V.OTHER_FRIENDS),
            fx(V.DEATHRATTLE, V.SUMMON_RANDOM, count=1),
            fx(V.DEATHRATTLE, V.GET_RANDOM, count=1),
            fx(V.DEATHRATTLE, V.SUMMON_FROM_HAND, count=1, pick="random")])
        minions = {m.name: m for m in (pool, busy, mk("Foe", 9, 9))}
        fight = Steered(minions, Warband("A", slots=[Slot("Busy"), Slot("Pooled")], hand=[Slot("Pooled")]),
                        Warband("B", slots=[Slot("Foe")]), rng=NoRng())
        fight.run()  # raises if any effect drew a number itself



class CombinedSummonTests(unittest.TestCase):
    def test_one_cards_body_with_two_parts_stats_and_effects(self):
        """Catches: stats not added, the partner's effects or keywords lost,
        the same part used twice, or the hand copy missing."""
        a = mk("Head", 3, 3, keywords=[V.TAUNT])
        b = mk("Legs", 5, 1, types=["Undead"], effects=[fx(V.DEATHRATTLE, V.DAMAGE, target=V.ALL_ENEMIES, amount=1)])
        fight = player_battle([mk("Me", 1, 1)], [mk("Foe", 0, 30)], [])
        fight.minions.update({"Head": a, "Legs": b})
        side, enemy = fight.sides
        fight.choose = lambda options: options[0]
        effect = fx(V.DEATHRATTLE, V.SUMMON_COMBINED, parts=["Head", "Legs", "Gone"], count=1, also_get=True)
        validate_effect(effect)
        side.game_bonus["Beast"] = [5, 0]  # not one of its types: no bonus
        side.game_bonus["Undead"] = [2, 0]  # the partner's type: it gets this game's bonus
        run_action(fight, effect, Moment(side.fighters[0], side, enemy, 1))
        made = side.fighters[1]
        self.assertEqual((made.name, made.attack, made.health), ("Head + Legs", 10, 4))
        self.assertIn(V.TAUNT, made.keywords)
        self.assertEqual([e["action"] for e, _ in made.effects], [V.DAMAGE])
        self.assertEqual([(f.name, f.attack) for f in side.hand], [("Head + Legs", 8)])  # bonus applies on the board
        made.keywords.add(V.REBORN)
        made.health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual([(f.name, f.attack, f.health) for f in side.fighters][1:], [("Head + Legs", 10, 1)])  # reborn as the creation
        with self.assertRaises(DataError):
            validate_effect(fx(V.DEATHRATTLE, V.SUMMON_COMBINED, parts=["Head"], count=1))



class OverflowTests(unittest.TestCase):
    def test_each_summon_with_no_room_runs_the_overflow_effect(self):
        """Catches: the overflow effect run for placed newcomers too, not at
        all, or once for the whole summon instead of once per extra."""
        bonus = {"trigger": V.DEATHRATTLE, "action": V.GAME_BUFF, "group": "Undead", "attack": 1, "health": 0}
        effect = fx(V.DEATHRATTLE, V.SUMMON, minion="Bone", count=5, overflow=bonus)
        validate_effect(effect)
        fight = player_battle([mk(f"M{i}", 1, 1) for i in range(V.BOARD_SIZE - 2)], [mk("Foe", 0, 30)], [])
        fight.minions["Bone"] = mk("Bone", 1, 1, types=["Undead"])
        side, enemy = fight.sides
        run_action(fight, effect, Moment(side.fighters[0], side, enemy, 1))
        self.assertEqual(len(side.fighters), V.BOARD_SIZE)
        self.assertEqual(side.game_bonus.get("Undead"), [3, 0])
        with self.assertRaises(DataError):
            validate_effect(fx(V.DEATHRATTLE, V.SUMMON, minion="Bone", count=1, overflow="x"))

    def test_a_summon_of_more_than_the_board_holds_is_allowed_and_capped(self):
        """Catches: a golden card's "summon ten" refused as invalid (it stopped the app at start-up),
        or the extra summons not stopping at the board's room."""
        bonus = {"trigger": V.DEATHRATTLE, "action": V.GAME_BUFF, "group": "Undead", "attack": 1, "health": 0}
        effect = fx(V.DEATHRATTLE, V.SUMMON, minion="Bone", count=10, overflow=bonus)
        validate_effect(effect)
        with self.assertRaisesRegex(DataError, "Summon count"):
            validate_effect({**effect, "count": V.MAX_SUMMON + 1})
        watcher = fx(V.EXCESS_SUMMON, V.BUFF, target=V.SELF, attack=1, health=0)
        fight = player_battle([mk("Owner", 1, 1, effects=[watcher])], [mk("Foe", 0, 30)], [])
        fight.minions["Bone"] = mk("Bone", 1, 1, types=["Undead"])
        side, enemy = fight.sides
        run_action(fight, effect, Moment(side.fighters[0], side, enemy, 1))
        self.assertEqual(len(side.fighters), V.BOARD_SIZE)
        self.assertEqual(side.game_bonus.get("Undead"), [4, 0])  # 10 summoned, 6 fit, 4 did not
        self.assertEqual(side.fighters[0].attack, 2)  # "would summon an excess minion": once for the effect



class BigSummonTests(unittest.TestCase):
    BONUS = {"trigger": V.DEATHRATTLE, "action": V.GAME_BUFF, "group": "Undead", "attack": 1, "health": 0}

    def fight(self, **fields):
        popper = mk("Pop", 1, 1, types=["Undead"], effects=[
            fx(V.DEATHRATTLE, V.SUMMON, minion="Bone", count=fields.pop("count", 100), overflow=self.BONUS, **fields)])
        return battle([popper], [mk("Foe", 2, 50)], extra=[mk("Bone", 1, 1, types=["Undead"])])

    def test_a_count_of_100_is_accepted_and_101_refused(self):
        """Catches: the summon limit tied to the board size, or no upper limit at all."""
        validate_effect(fx(V.DEATHRATTLE, V.SUMMON, minion="Bone", count=100))
        with self.assertRaisesRegex(DataError, "Summon count"):
            validate_effect(fx(V.DEATHRATTLE, V.SUMMON, minion="Bone", count=101))

    def test_the_chain_limit_counts_summoning_effects_not_minions(self):
        """Catches: the limit counting minions again (a summon of 60 then uses up 60), a call past
        the limit still placing minions or running its overflow, or the cut not flagged."""
        fight = self.fight(count=1)
        side, enemy = fight.sides
        fight._chain_depth = 1   # inside one effect's chain
        bone = fight.minions["Bone"]
        fight.summon_into(side, enemy, 0, [fight.new_fighter(bone) for _ in range(60)])
        for _ in range(V.MAX_CHAIN_SUMMONS - 1):
            fight.summon_into(side, enemy, 0, [fight.new_fighter(bone)])
        self.assertFalse(fight.capped)  # exactly the limit: fine
        before = len(side.fighters)
        self.assertEqual(fight.summon_into(side, enemy, 0, [fight.new_fighter(bone)]), 0)
        self.assertTrue(fight.capped and fight.last_cut)
        self.assertEqual(len(side.fighters), before)

    def test_an_endless_chain_is_cut_flagged_and_reaches_the_results(self):
        """Catches: a chain over the limit running on (or crashing), not being flagged, or the flag
        not reaching the odds output the user reads."""
        echo = mk("Echo", 0, 50, effects=[fx(V.EXCESS_SUMMON, V.SUMMON, minion="Bone", count=1)])
        popper = mk("Pop", 1, 1, keywords=[V.TAUNT], effects=[fx(V.DEATHRATTLE, V.SUMMON, minion="Bone", count=10)])
        endless = battle([popper, echo] + [mk("F", 0, 9)] * 5,
                         [mk("Foe", 2, 50)], extra=[mk("Bone", 1, 1, types=["Undead"])])
        setup = self._setup(endless)   # the warbands as they start (run() changes the boards)
        over = endless.run()   # each Bone with no room sets off another summon with no room
        self.assertTrue(over.capped)
        self.assertTrue(any(f"went past {V.MAX_CHAIN_SUMMONS}" in line for line in over.log))
        self.assertFalse(self.fight(count=100).run().capped)   # one summon of 100: one effect
        stats = run_many(*setup, runs=3)
        self.assertEqual(stats.capped, 3)
        self.assertTrue(any("WARNING" in line for line in summary_lines(stats, "A", "B")))
        quiet = run_many(*self._setup(self.fight(count=100)), runs=3)
        self.assertFalse(any("WARNING" in line for line in summary_lines(quiet, "A", "B")))

    @staticmethod
    def _setup(fight):
        return fight.minions, *[Warband(s.label, 1, [Slot(f.name) for f in s.fighters]) for s in fight.sides]

    def chain(self, limit=None):
        """A full board where one deathrattle starts a chain: every summon with no room sets off one more
        summon with no room, each inside the last (limit: how many times the listener may run)."""
        echo = mk("Echo", 0, 50, effects=[fx(V.EXCESS_SUMMON, V.SUMMON, minion="Bone", count=1,
                                              **({"limit": limit} if limit else {}))])
        popper = mk("Pop", 1, 1, keywords=[V.TAUNT],
                    effects=[fx(V.DEATHRATTLE, V.SUMMON, minion="Bone", count=10)])
        return battle([popper, echo] + [mk("F", 0, 9)] * 5, [mk("Foe", 2, 50)],
                      extra=[mk("Bone", 1, 1, types=["Undead"])])

    def test_a_chain_500_deep_runs_to_its_end(self):
        """Catches: a deep chain stopped by Python's own depth limit (it used to end, unflagged, as a
        tie at about 140 nested steps), cut by the chain limit too early, or reported as an error."""
        fight = self.chain(limit=500)
        echo = next(f for f in fight.sides[0].fighters if f.name == "Echo")
        result = fight.run()
        self.assertEqual(echo.runs, {0: 500})
        self.assertEqual(fight._chain_summons, 501)   # the deathrattle's summon + 500, all one chain
        self.assertFalse(result.capped)
        self.assertEqual(result.error, "")
        self.assertFalse(any("Battle stopped" in line for line in result.log))

    def test_a_chain_past_1000_hits_the_limit_and_is_flagged(self):
        """Catches: the chain limit not reached (another stop first) or not flagged at the real limit."""
        fight = self.chain(limit=V.MAX_CHAIN_SUMMONS + 1)
        result = fight.run()
        self.assertEqual(V.MAX_CHAIN_SUMMONS, 1000)
        self.assertTrue(result.capped)
        self.assertEqual(fight._chain_summons, V.MAX_CHAIN_SUMMONS)
        self.assertEqual(result.error, "")

    def test_a_program_error_in_a_battle_is_flagged_never_a_tie(self):
        """Catches: an unexpected error inside an effect scored as a tie (silently), left out of the
        warning, or counted in the odds; a data problem must still be raised."""
        def broken(battle, effect, moment):
            raise RuntimeError("planted")
        fight = self.chain(limit=3)
        setup = self._setup(fight)
        with mock.patch.dict("autobattle.actions.ACTION_STEPS", {V.SUMMON: broken}):
            result = fight.run()
            stats = run_many(*setup, runs=4, seed=1)
        self.assertIsNone(result.winner)
        self.assertIn("RuntimeError: planted", result.error)
        self.assertEqual((stats.runs, stats.errors, stats.ties, stats.wins_a + stats.wins_b), (4, 4, 0, 0))
        self.assertTrue(any("4 of 4 battles hit a program error" in line for line in summary_lines(stats, "A", "B")))

        def bad_data(battle, effect, moment):
            raise DataError("no such minion")
        with mock.patch.dict("autobattle.actions.ACTION_STEPS", {V.SUMMON: bad_data}):
            with self.assertRaises(DataError):
                self.chain(limit=3).run()

    def test_a_summon_of_100_does_not_slow_a_combat(self):
        """Catches: the overflow and excess-summon loops (one per extra minion) making a big summon slow.
        Measured when written: about 4 ms per combat here (0.1 ms with a summon of 1); the limit is 75x that."""
        start = time.perf_counter()
        for seed in range(20):
            fight = self.fight()
            fight.rng.seed(seed)
            fight.run()
        self.assertLess((time.perf_counter() - start) / 20, 0.3)


class AuraTests(unittest.TestCase):
    def test_aura_counted_at_start_follows_the_board(self):
        """Catches: an aura added on top of shown stats at the start, not
        removed when the giver dies, missing for a newcomer of the type,
        given to the giver itself or to other types, or carried by a copy."""
        aura = {"trigger": V.ALWAYS, "action": V.AURA_ATTACK, "attack": 1, "type": "Undead"}
        validate_effect(aura)
        fight = player_battle([mk("Giver", 3, 3, types=["Undead"], effects=[aura]),
                               mk("Ud", 5, 5, types=["Undead"]), mk("Beast", 5, 5, types=["Beast"])],
                              [mk("Foe", 0, 30)], [])
        fight.minions["New"] = mk("New", 2, 2, types=["Undead"])
        side, enemy = fight.sides
        stats = lambda: [(f.name, f.attack) for f in side.fighters]
        self.assertEqual(stats(), [("Giver", 3), ("Ud", 5), ("Beast", 5)])  # as shown: already counted
        fight.summon_into(side, enemy, 3, [fight.new_fighter(fight.minions["New"])])
        self.assertEqual(stats(), [("Giver", 3), ("Ud", 5), ("Beast", 5), ("New", 3)])
        copy = fight.copy_fighter(side.fighters[1])
        side.remove(side.fighters[0])
        self.assertEqual(stats(), [("Ud", 4), ("Beast", 5), ("New", 2)])
        self.assertEqual(copy.attack, 4)  # a copy starts without the aura
        fight.minions["Giver2"] = mk("Giver2", 2, 2, types=["Undead"], effects=[aura])
        fight.summon_into(side, enemy, 0, [fight.new_fighter(fight.minions["Giver2"])])
        self.assertEqual(stats()[:2], [("Giver2", 2), ("Ud", 5)])  # never its own aura

    def test_health_aura_follows_the_board_and_never_kills(self):
        """Catches: health left out of auras, a lost aura taking back damage
        already taken or killing a minion, a dead minion revived by a new
        aura, or a copy carrying the aura's health."""
        aura = fx(V.ALWAYS, V.AURA_ATTACK, attack=0, health=3)
        validate_effect(aura)
        with self.assertRaises(DataError):  # an aura that gives nothing
            validate_effect(fx(V.ALWAYS, V.AURA_ATTACK, attack=0))
        fight = player_battle([mk("Giver", 1, 1, effects=[aura]), mk("Ally", 4, 5)], [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        giver, ally = side.fighters
        stats = lambda: [(f.attack, f.health) for f in side.fighters]
        self.assertEqual(stats(), [(1, 1), (4, 5)])  # shown stats already include it
        fight.summon_into(side, enemy, 2, [fight.new_fighter(mk("New", 2, 2))])
        self.assertEqual(stats()[2], (2, 5))
        self.assertEqual(fight.copy_fighter(ally).bare_stats, (4, 2))  # a copy starts without the aura's 3
        fight.deal(None, ally, 4)  # 5 -> 1 left, 4 damage taken
        side.remove(giver)
        self.assertEqual(ally.health, 1)  # lost its 3, never below 1; the hit taken stays taken
        fight.summon_into(side, enemy, 0, [fight.new_fighter(mk("G2", 1, 1, effects=[aura]))])
        self.assertEqual(ally.health, 4)  # a new giver: +3 again
        ally.health = 0  # dead, still on the board until its death is handled
        side.remove(side.fighters[0])
        self.assertEqual(ally.health, 0)  # losing an aura does not bring it back

    def test_player_card_aura_reaches_all_minions_and_newcomers(self):
        """Catches: a trinket's aura refused or ignored, skipping minions of
        other types, missing newcomers, or counted twice at the start."""
        aura = fx(V.ALWAYS, V.AURA_ATTACK, attack=2, health=1)
        trinket = PlayerCard("Charm", V.TRINKET, [aura])
        validate_player_card(trinket)
        with self.assertRaises(DataError):  # an aura counting its own minion's deaths needs a minion
            validate_player_card(PlayerCard("Bad", V.TRINKET, [fx(V.ALWAYS, V.AURA_PER_DEAD, attack=1, health=0)]))
        fight = player_battle([mk("A", 3, 3, types=["Beast"]), mk("B", 3, 3)], [mk("Foe", 0, 30)], [trinket])
        side, enemy = fight.sides
        self.assertEqual([(f.attack, f.health) for f in side.fighters], [(3, 3), (3, 3)])
        fight.summon_into(side, enemy, 2, [fight.new_fighter(mk("New", 1, 1, types=["Mech"]))])
        self.assertEqual([(f.attack, f.health) for f in side.fighters][2], (3, 2))
        typed = PlayerCard("Beastly", V.TRINKET, [{**aura, "type": "Beast"}])
        fight = player_battle([mk("A", 3, 3, types=["Beast"])], [mk("Foe", 0, 30)], [typed])
        side, enemy = fight.sides
        fight.summon_into(side, enemy, 1, [fight.new_fighter(mk("M", 1, 1, types=["Mech"])),
                                           fight.new_fighter(mk("Be", 1, 1, types=["Beast"]))])
        self.assertEqual([(f.attack, f.health) for f in side.fighters][1:], [(1, 1), (3, 2)])

    def test_revived_minion_does_not_count_an_aura_twice(self):
        """Catches: peak stats that include an aura, so a minion brought back from the
        dead gets the aura once in its stats and again from the aura itself."""
        trinket = PlayerCard("Charm", V.TRINKET, [fx(V.ALWAYS, V.AURA_ATTACK, attack=2, health=1)])
        caller = mk("Caller", 0, 1, effects=[fx(V.DEATHRATTLE, V.SUMMON_DEAD, count=1)])
        fight = player_battle([caller, mk("Big", 0, 50)], [mk("Wall", 0, 50)], [trinket])
        side, enemy = fight.sides
        fight.summon_into(side, enemy, 0, [fight.new_fighter(mk("Cat", 3, 3))])  # gets the aura: 5/4
        cat = side.fighters[0]
        self.assertEqual((cat.attack, cat.health), (5, 4))
        cat.health = 0
        fight._resolve_deaths(*fight.sides)
        side.fighters[0].health = 0  # the caller, now first
        fight._resolve_deaths(*fight.sides)
        cat = next(f for f in side.fighters if f.name == "Cat")
        self.assertEqual((cat.attack, cat.health), (5, 4))  # the aura once, not twice

    def test_per_dead_aura_counts_this_combats_friendly_deaths(self):
        """Catches: counting enemy deaths, deaths of the wrong group (a golden
        copy counts as its card), the bonus not appearing when the death is
        handled, a newcomer missing the deaths so far, other minions getting
        it, or a copy carrying it."""
        knight_aura = fx(V.ALWAYS, V.AURA_PER_DEAD, attack=4, health=2, group="Knight")
        validate_effect(knight_aura)
        for bad in (dict(group=""), dict(attack=0, health=0)):
            with self.assertRaises(DataError):
                validate_effect({**knight_aura, **bad})
        knight = mk("Knight", 1, 1, effects=[knight_aura])
        fight = player_battle([knight, mk("Knight (golden)", 2, 2), mk("Pal", 1, 1), mk("Bystander", 5, 5)],
                              [mk("Foe", 1, 1)], [])
        side, enemy = fight.sides
        stats = lambda: [(f.name, f.attack, f.health) for f in side.fighters]
        for dead in (side.fighters[2], side.fighters[1]):  # another minion, then a golden Knight (last)
            dead.health = 0
            fight._resolve_deaths(side, enemy)
        self.assertEqual(stats(), [("Knight", 5, 3), ("Bystander", 5, 5)])  # only the Knight's death counts
        enemy.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual(stats()[0], ("Knight", 5, 3))  # the enemy's death does not
        fight.summon_into(side, enemy, 2, [fight.new_fighter(knight)])
        self.assertEqual(stats()[2], ("Knight", 5, 3))  # a newcomer has the deaths so far
        self.assertEqual(fight.copy_fighter(side.fighters[0]).bare_stats, (1, 1))

    def test_hero_health_auras(self):
        """Catches: hero damage counted as armor or health left, an unknown hero health
        counting as low, the limit off by one, the bonus given to other minions,
        a bad limit accepted, or a copy carrying the bonus."""
        per_damage = fx(V.ALWAYS, V.AURA_PER_HERO_DAMAGE, attack=1, health=2)
        low = fx(V.ALWAYS, V.AURA_HERO_LOW, attack=30, health=30, at_most=15)
        for good in (per_damage, low):
            validate_effect(good)
        for bad in (dict(attack=0, health=0), dict(at_most=0)):
            with self.assertRaises(DataError):
                validate_effect({**low, **bad})
        with self.assertRaises(DataError):
            validate_effect({**per_damage, "attack": 0, "health": 0})
        self.assertIn("each damage", describe_effect(per_damage))
        self.assertIn("15 health or less", describe_effect(low))

        fight = player_battle([mk("Pain", 1, 1, effects=[per_damage]), mk("Vow", 1, 1, effects=[low]),
                               mk("Pal", 1, 1)], [mk("Foe", 0, 9)], [])
        side = fight.sides[0]
        for damage, health, expect in ((5, 16, [(6, 11), (1, 1), (1, 1)]), (0, 15, [(1, 1), (31, 31), (1, 1)]),
                                       (3, None, [(4, 7), (1, 1), (1, 1)])):
            side.hero_damage, side.hero_health = damage, health
            refresh_auras(side)
            self.assertEqual([(f.attack, f.health) for f in side.fighters], expect)
        self.assertEqual(fight.copy_fighter(side.fighters[0]).bare_stats, (1, 1))

    def test_destroyed_minion_comes_back_with_its_aura_once(self):
        """Catches: a returning copy keeping the aura it had and getting it again."""
        aura = fx(V.ALWAYS, V.AURA_ATTACK, attack=2, health=0)
        mark = fx(V.START_OF_COMBAT, V.DESTROY, target=V.RIGHTMOST_FRIEND, **{V.RETURN_COPY: True})
        fight = player_battle([mk("Giver", 1, 1, effects=[aura, mark]), mk("Pawn", 3, 3)], [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        fight._start_of_combat()  # Pawn's shown 3 attack already includes the aura
        fight._resolve_deaths(side, enemy)
        self.assertEqual([(f.name, f.attack) for f in side.fighters], [("Giver", 1), ("Pawn", 3)])



class CopyMinionTests(unittest.TestCase):
    def test_become_an_exact_copy_of_the_left_minion(self):
        """Catches: copying the card instead of its current stats and
        keywords, the wrong neighbour, the copy summoned (moved or counted as
        a summon), or the copy's own start-of-combat effect running."""
        grow = fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=5, health=5)
        left = mk("Queen", 5, 5, effects=[grow])
        shifty = mk("Shifty", 6, 15, effects=[fx(V.START_OF_COMBAT, V.BECOME_COPY)])
        validate_effect(fx(V.START_OF_COMBAT, V.BECOME_COPY))
        fight = player_battle([left, shifty, mk("Other", 1, 1)], [mk("Foe", 0, 30)], [])
        side = fight.sides[0]
        side.fighters[0].keywords.add(V.DIVINE_SHIELD)
        fight._start_of_combat()
        self.assertEqual([(f.name, f.attack, f.health) for f in side.fighters],
                         [("Queen", 10, 10), ("Queen", 10, 10), ("Other", 1, 1)])
        self.assertIn(V.DIVINE_SHIELD, side.fighters[1].keywords)

    def test_copy_left_most_deathrattles_except_own_card(self):
        """Catches: copying from minions without a deathrattle, more than
        `count` minions, the owner's own card (or its golden copy), or none."""
        rattle = lambda n: fx(V.DEATHRATTLE, V.DAMAGE, target=V.ALL_ENEMIES, amount=n)
        effect = fx(V.START_OF_COMBAT, V.COPY_DEATHRATTLES, count=2)
        validate_effect(effect)
        fight = player_battle([mk("Pilot (golden)", 1, 1, effects=[rattle(9)]), mk("Plain", 1, 1),
                               mk("Pilot", 1, 1, effects=[effect]), mk("A", 1, 1, effects=[rattle(1)]),
                               mk("B", 1, 1, effects=[rattle(2)]), mk("C", 1, 1, effects=[rattle(3)])],
                              [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        owner = side.fighters[2]
        run_action(fight, effect, Moment(owner, side, enemy, 3))
        self.assertEqual([e["amount"] for e, _ in owner.attached_effects], [1, 2])



class ShieldHitsTests(unittest.TestCase):
    def test_a_shield_given_again_takes_more_hits(self):
        """Catches: extra hits given to a minion without a shield, a held hit
        doing damage or counting as losing the shield, or the shield never breaking."""
        effect = fx(V.START_OF_COMBAT, V.GIVE_KEYWORD, target=V.ALL_FRIENDS, keyword=V.DIVINE_SHIELD, extra_hits=2)
        validate_effect(effect)
        with self.assertRaises(DataError):
            validate_effect(fx(V.START_OF_COMBAT, V.GIVE_KEYWORD, target=V.ALL_FRIENDS, keyword=V.TAUNT, extra_hits=2))
        fight = player_battle([mk("Shielded", 1, 10, keywords=[V.DIVINE_SHIELD]), mk("Bare", 1, 10)],
                              [mk("Foe", 0, 30)], [])
        side, enemy = fight.sides
        run_action(fight, effect, Moment(side.fighters[0], side, enemy, 1))
        shielded, bare = side.fighters
        self.assertEqual((shielded.shield_hits, bare.shield_hits), (2, 0))
        lost = []
        fight._fire_friends = lambda trigger, *a, **k: lost.append(trigger)
        for _ in range(2):
            fight.deal(None, shielded, 5)
            fight._drain()
        self.assertEqual((shielded.health, V.DIVINE_SHIELD in shielded.keywords, lost), (10, True, []))
        fight.deal(None, shielded, 5)
        self.assertEqual((shielded.health, V.DIVINE_SHIELD in shielded.keywords), (10, False))


class DamageAndAttackEventTests(unittest.TestCase):
    """R19 group 1: "after another friendly <type> deals damage" and "after a friendly minion attacks"."""

    def test_friend_dealing_damage_triggers_only_for_real_minion_damage(self):
        """Catches: firing for the owner's own hits, for another type, for effect damage, for a hit a
        divine shield absorbed, or not firing for a hit the friend took back while attacked."""
        watcher = mk("Watcher", 1, 50, types=["Demon"], effects=[fx(V.FRIEND_DEALS_DAMAGE, V.BUFF, target=V.SELF,
                                                                      attack=2, health=2, event_type="Demon")])
        fight = battle([watcher, mk("Imp", 3, 50, types=["Demon"]), mk("Cat", 3, 50, types=["Beast"])],
                       [mk("Foe", 1, 50, keywords=[V.DIVINE_SHIELD])])
        side, enemy = fight.sides
        watcher_fighter, imp, cat = side.fighters
        foe = enemy.fighters[0]
        fight.deal(imp, foe, 3)          # the shield absorbs it: no damage was dealt
        fight._drain()
        self.assertEqual(watcher_fighter.attack, 1)
        fight.deal(imp, foe, 3)          # a real hit by a Demon
        fight._drain()
        self.assertEqual((watcher_fighter.attack, watcher_fighter.health), (3, 52))
        fight.deal(cat, foe, 3)          # a Beast: not counted
        fight.deal(None, foe, 3)         # an effect: not a minion dealing damage
        fight.deal(watcher_fighter, foe, 3)  # the owner itself: "another"
        fight._drain()
        self.assertEqual(watcher_fighter.attack, 3)
        fight.deal(foe, imp, 1)          # an enemy dealing damage to a Demon is not a friend dealing it
        fight._drain()
        self.assertEqual(watcher_fighter.attack, 3)

    def test_a_demon_hit_taken_back_counts(self):
        """Catches: only the attacker's hit counting; the damage a defending Demon deals back is damage too."""
        watcher = mk("Watcher", 0, 50, effects=[fx(V.FRIEND_DEALS_DAMAGE, V.BUFF, target=V.SELF, attack=1, health=0,
                                                    event_type="Demon")])
        fight = battle([watcher, mk("Imp", 2, 50, keywords=[V.TAUNT], types=["Demon"])], [mk("Foe", 4, 50)])
        side, enemy = fight.sides
        fight._attack(enemy.fighters[0], enemy, side)  # the foe must hit the taunting Imp, which hits back
        self.assertEqual(side.fighters[0].attack, 1)

    def test_after_a_friend_attacks_includes_the_attacker_and_a_player_card_can_use_it(self):
        """Catches: the trigger skipping the attacker itself, not working for a player card, firing
        once per swing wrongly (windfury swings twice), or killing a minion that did not attack."""
        doom = PlayerCard("Venom", V.QUEST_REWARD, [fx(V.ALWAYS, V.AURA_ATTACK, attack=1, health=1),
                                                    fx(V.FRIEND_AFTER_ATTACK, V.DESTROY, target=V.EVENT_MINION)])
        validate_player_card(doom)
        fight = player_battle([mk("A", 2, 20), mk("B", 2, 20)], [mk("Foe", 1, 50)], [doom])
        result = fight.run()
        names = [line for line in result.log if " dies" in line]
        self.assertTrue(any("A: A dies" in line for line in names))
        self.assertTrue(any("A: B dies" in line for line in names))
        self.assertEqual(len([line for line in result.log if " attacks " in line and line.startswith("A: ")]), 2)


class StatsGainedTests(unittest.TestCase):
    """R19 group 2: "once this reaches N Attack", "whenever this gains stats", the Deity's stats, half attack."""

    def survivor(self, **extra):
        return mk("Survivor", 3, 3, effects=[fx(V.REACHES_ATTACK, V.GIVE_KEYWORD, target=V.SELF, keyword=V.DIVINE_SHIELD,
                                                at_least=6, limit=1, **extra)])

    def give(self, fight, attack, health=0, target=0):
        side, enemy = fight.sides
        run_action(fight, fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=attack, health=health),
                   Moment(side.fighters[target], side, enemy, target + 1))

    def test_mission_fires_once_when_attack_first_reaches_the_number(self):
        """Catches: firing below the number, firing for a minion already past it, firing twice,
        or a health-only buff counting."""
        fight = battle([self.survivor()], [mk("Foe", 0, 30)])
        me = fight.sides[0].fighters[0]
        self.give(fight, 2)
        self.give(fight, 0, 5)
        self.assertNotIn(V.DIVINE_SHIELD, me.keywords)          # 5 attack: not yet
        self.give(fight, 1)
        self.assertIn(V.DIVINE_SHIELD, me.keywords)             # 6: done
        me.keywords.discard(V.DIVINE_SHIELD)
        self.give(fight, 3)
        self.assertNotIn(V.DIVINE_SHIELD, me.keywords)          # limit 1: never again
        past = battle([mk("Old", 8, 3, effects=self.survivor().effects)], [mk("Foe", 0, 30)])
        self.give(past, 1)
        self.assertNotIn(V.DIVINE_SHIELD, past.sides[0].fighters[0].keywords)  # it was past 6 already

    def test_mission_counts_a_big_jump_and_gems(self):
        """Catches: only +1 steps counting (a +4 jump over the number must fire), gems not counting."""
        fight = battle([self.survivor()], [mk("Foe", 0, 30)])
        self.give(fight, 4)
        self.assertIn(V.DIVINE_SHIELD, fight.sides[0].fighters[0].keywords)
        gem = battle([mk("Gemmed", 5, 3, effects=self.survivor().effects)], [mk("Foe", 0, 30)])
        gem.sides[0].gem_attack = 2
        side, enemy = gem.sides
        run_action(gem, fx(V.START_OF_COMBAT, V.PLAY_GEM, target=V.SELF), Moment(side.fighters[0], side, enemy, 1))
        self.assertIn(V.DIVINE_SHIELD, side.fighters[0].keywords)

    def test_mission_effect_cannot_set_itself_off_again(self):
        """Catches: an attack buff run by the mission re-firing the mission forever."""
        loop = mk("Loop", 1, 1, effects=[fx(V.REACHES_ATTACK, V.BUFF, target=V.SELF, attack=1, health=0, at_least=2)])
        fight = battle([loop], [mk("Foe", 0, 30)])
        self.give(fight, 1)
        self.assertEqual(fight.sides[0].fighters[0].attack, 3)

    def test_mission_fields_are_checked(self):
        """Catches: a mission with no number, or a number on a trigger that has no use for it."""
        with self.assertRaisesRegex(DataError, "At least"):
            validate_effect(fx(V.REACHES_ATTACK, V.GIVE_KEYWORD, target=V.SELF, keyword=V.TAUNT))
        with self.assertRaisesRegex(DataError, "at least"):
            validate_effect(fx(V.DEATHRATTLE, V.GIVE_KEYWORD, target=V.SELF, keyword=V.TAUNT, at_least=4))
        validate_effect(fx(V.REACHES_ATTACK, V.GIVE_KEYWORD, target=V.SELF, keyword=V.TAUNT, at_least=4))
        self.assertIn("reaches 4 Attack", describe_effect(
            fx(V.REACHES_ATTACK, V.GIVE_KEYWORD, target=V.SELF, keyword=V.TAUNT, at_least=4)))

    def rule(self):
        return PlayerCard("Rule", V.HIDDEN_RULE, [fx(V.AVENGE, V.SUMMON, avenge=2, minion="God", count=1,
                                                      attack=0, health=0, counters={"attack": 2, "health": 3},
                                                      event_type="Beast")])

    def test_gaining_stats_passes_the_gain_to_the_deity(self):
        """Catches: the whole stat (not the gain) passed on, attack and health swapped, nothing stored
        for the sleeping god, a minion that did not gain stats reacting, an effect looping on itself."""
        soldier = mk("Soldier", 4, 6, effects=[fx(V.GAINS_STATS, V.BUFF, target=V.WOKEN_MINION, attack=0, health=0,
                                                   plus_stat={"attack": "gained_attack", "health": "gained_health"})])
        fight = player_battle([soldier, mk("Pal", 1, 1)], [mk("Foe", 0, 30)], [self.rule()], values=[2, 5, 7])
        side, enemy = fight.sides
        player = side.players[0]
        run_action(fight, fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=3, health=2),
                   Moment(side.fighters[0], side, enemy, 1))
        self.assertEqual(player.values, [2, 8, 9])
        run_action(fight, fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=4),
                   Moment(side.fighters[1], side, enemy, 2))  # the Pal, not the Soldier
        self.assertEqual(player.values, [2, 8, 9])
        run_action(fight, fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=1),
                   Moment(side.fighters[0], side, enemy, 1))
        self.assertEqual(player.values, [2, 8, 10])

    def test_start_of_combat_gain_of_the_deitys_stats(self):
        """Catches: counters 2 and 3 swapped, no Deity (no rule) giving something, stats not added."""
        eye = mk("Eye", 1, 1, effects=[fx(V.START_OF_COMBAT, V.BUFF, target=V.SELF, attack=0, health=0,
                                           plus_stat={"attack": "deity_attack", "health": "deity_health"})])
        fight = player_battle([eye], [mk("Foe", 0, 30)], [self.rule()], values=[2, 5, 7])
        fight._start_of_combat()
        self.assertEqual(str(fight.sides[0].fighters[0]), "Eye 6/8")
        none = battle([eye], [mk("Foe", 0, 30)])
        none._start_of_combat()
        self.assertEqual(str(none.sides[0].fighters[0]), "Eye 1/1")

    def test_half_each_targets_attack_rounds_down(self):
        """Catches: full attack, rounding up, a negative or zero attack giving health, one minion's number used for all."""
        effect = fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS, attack=0, health=0,
                    plus_stat={"health": "target_half_attack"})
        validate_effect(effect)
        with self.assertRaisesRegex(DataError, "Only"):
            validate_effect(fx(V.START_OF_COMBAT, V.DAMAGE, target=V.ALL_ENEMIES, amount=1,
                               plus_stat={"amount": "target_half_attack"}))
        fight = battle([mk("A", 7, 2), mk("B", 4, 2), mk("C", 1, 2), mk("D", 0, 2)], [mk("Foe", 0, 30)])
        side, enemy = fight.sides
        run_action(fight, effect, Moment(side.fighters[0], side, enemy, 1))
        self.assertEqual([f.health for f in side.fighters], [2 + 3, 2 + 2, 2, 2])
        self.assertEqual([f.attack for f in side.fighters], [7, 4, 1, 0])


class BattlecryAndGemEventTests(unittest.TestCase):
    """R19 group 3: battlecries twice, "after you trigger a battlecry", right-most battlecry, gems on friends, hand discard."""

    def cry(self, name="Cryer", **extra):
        return mk(name, 1, 20, effects=[fx(V.BATTLECRY, V.BUFF, target=V.SELF, attack=1, health=0, **extra)])

    def set_off(self, fight, who=1, owner=0):
        side, enemy = fight.sides
        run_action(fight, fx(V.START_OF_COMBAT, V.TRIGGER_BATTLECRIES, target=V.SELF), Moment(side.fighters[who], side, enemy, who + 1))

    def test_brann_makes_battlecries_run_extra_times_and_the_biggest_count_wins(self):
        """Catches: no extra run, counts of two Branns added up, a dead Brann still counting,
        a player card's rule ignored, the extra runs missing for the deathrattle side."""
        brann = mk("Brann", 1, 20, effects=[fx(V.ALWAYS, V.EXTRA_BATTLECRIES, count=1)])
        golden = mk("Golden Brann", 1, 20, effects=[fx(V.ALWAYS, V.EXTRA_BATTLECRIES, count=2)])
        self.assertEqual(Battle.battlecry_runs(battle([self.cry()], [mk("Foe", 0, 9)]).sides[0]), 1)
        fight = battle([brann, self.cry()], [mk("Foe", 0, 9)])
        self.set_off(fight)
        self.assertEqual(fight.sides[0].fighters[1].attack, 3)       # 1 + two runs
        fight = battle([brann, golden, self.cry()], [mk("Foe", 0, 9)])
        self.set_off(fight, who=2)
        self.assertEqual(fight.sides[0].fighters[2].attack, 4)       # three runs, not four
        fight = battle([brann, self.cry()], [mk("Foe", 0, 9)])
        fight.sides[0].fighters[0].health = 0
        self.assertEqual(Battle.battlecry_runs(fight.sides[0]), 1)   # a dead Brann does not count
        card = PlayerCard("Blessing", V.PLAYER_ENCHANTMENT, [fx(V.ALWAYS, V.EXTRA_BATTLECRIES, count=1)])
        validate_player_card(card)
        fight = player_battle([self.cry()], [mk("Foe", 0, 9)], [card])
        self.set_off(fight, who=0)
        self.assertEqual(fight.sides[0].fighters[0].attack, 3)

    def test_player_owned_extra_deathrattles_count(self):
        """Catches: only minions' "deathrattles trigger twice" read, a player card's (e.g. a spell's) ignored."""
        card = PlayerCard("Tribute", V.PLAYER_ENCHANTMENT, [fx(V.ALWAYS, V.EXTRA_DEATHRATTLES, count=1)])
        validate_player_card(card)
        fight = player_battle([mk("A", 1, 1), mk("B", 1, 1)], [mk("Foe", 0, 9)], [card])
        self.assertEqual(Battle.deathrattle_runs(fight.sides[0]), 2)
        plain = player_battle([mk("A", 1, 1)], [mk("Foe", 0, 9)], [])
        self.assertEqual(Battle.deathrattle_runs(plain.sides[0]), 1)

    def test_after_you_trigger_a_battlecry_fires_once_per_run(self):
        """Catches: no trigger, one trigger however many runs, firing for a minion without a battlecry."""
        kal = mk("Kal", 1, 1, types=["Dragon"], effects=[fx(V.FRIEND_BATTLECRY, V.BUFF, target=V.SELF, attack=2, health=2)])
        brann = mk("Brann", 1, 20, effects=[fx(V.ALWAYS, V.EXTRA_BATTLECRIES, count=1)])
        fight = battle([kal, self.cry()], [mk("Foe", 0, 9)])
        self.set_off(fight)
        self.assertEqual(fight.sides[0].fighters[0].attack, 3)
        quiet = battle([kal, mk("Quiet", 1, 1)], [mk("Foe", 0, 9)])
        self.set_off(quiet)
        self.assertEqual(quiet.sides[0].fighters[0].attack, 1)
        fight = battle([kal, brann, self.cry()], [mk("Foe", 0, 9)])
        self.set_off(fight, who=2)
        self.assertEqual(fight.sides[0].fighters[0].attack, 5)       # two runs, two reactions

    def test_rightmost_battlecry_friend(self):
        """Catches: the leftmost chosen, the owner chosen, minions without a battlecry chosen, a crash with none."""
        owner = mk("Owner", 1, 1)
        fight = battle([self.cry("A"), mk("Plain", 1, 1), self.cry("B"), owner, self.cry("C")], [mk("Foe", 0, 9)])
        side, enemy = fight.sides
        picked = pick_targets(fight, fx(V.RALLY, V.TRIGGER_BATTLECRIES, target=V.RIGHTMOST_BATTLECRY_FRIEND),
                              Moment(side.fighters[3], side, enemy, 4))
        self.assertEqual([f.name for f in picked], ["C"])
        none = battle([owner, mk("Plain", 1, 1)], [mk("Foe", 0, 9)])
        s2, e2 = none.sides
        self.assertEqual(pick_targets(none, fx(V.RALLY, V.TRIGGER_BATTLECRIES, target=V.RIGHTMOST_BATTLECRY_FRIEND),
                                      Moment(s2.fighters[0], s2, e2, 1)), [])

    def test_a_gem_on_a_friend_tells_the_watcher_a_limited_number_of_times_and_never_loops(self):
        """Catches: no trigger, only gems on the watcher itself, a missing limit, a watcher that plays
        a gem looping on itself."""
        watcher = mk("Endurer", 1, 50, effects=[fx(V.FRIEND_GEM_PLAYED, V.GIVE_KEYWORD, target=V.EVENT_MINION,
                                                    keyword=V.RESILIENT, limit=2)])
        fight = battle([watcher, mk("Pal", 1, 1), mk("Pal2", 1, 1), mk("Pal3", 1, 1)], [mk("Foe", 0, 9)])
        side, enemy = fight.sides
        gem = fx(V.START_OF_COMBAT, V.PLAY_GEM, target=V.SELF)
        for who in (1, 2, 3):
            run_action(fight, gem, Moment(side.fighters[who], side, enemy, who + 1))
        self.assertEqual([V.RESILIENT in f.keywords for f in side.fighters], [False, True, True, False])
        loop = mk("Loop", 1, 1, effects=[fx(V.FRIEND_GEM_PLAYED, V.PLAY_GEM, target=V.EVENT_MINION)])
        fight = battle([loop, mk("Pal", 1, 1)], [mk("Foe", 0, 9)])
        side, enemy = fight.sides
        run_action(fight, gem, Moment(side.fighters[1], side, enemy, 2))
        self.assertEqual(side.fighters[1].attack, 1 + 2 * side.gem_attack)  # the first gem and one reply, then stop

    def test_discarding_hand_cards_to_summon(self):
        """Catches: summoning without enough cards, discarding the wrong (left) cards, not discarding."""
        copy = mk("Copy", 5, 5)
        cry = fx(V.DEATHRATTLE, V.SUMMON, minion="Copy", count=1, discard_hand=2)
        validate_effect(cry)
        with self.assertRaises(DataError):
            validate_effect(fx(V.DEATHRATTLE, V.SUMMON, minion="Copy", count=1, discard_hand=0))
        self.assertIn("discard your 2", describe_effect(cry))
        hand = [Slot("H1"), Slot("H2"), Slot("H3")]
        extra = [copy, mk("H1", 1, 1), mk("H2", 1, 1), mk("H3", 1, 1)]
        fight = battle([mk("Rep", 1, 1, effects=[cry])], [mk("Foe", 0, 9)], extra=extra, hand_a=hand)
        side, enemy = fight.sides
        run_action(fight, cry, Moment(side.fighters[0], side, enemy, 1))
        self.assertEqual([f.name for f in side.hand], ["H1"])
        self.assertEqual([f.name for f in side.fighters], ["Rep", "Copy"])
        run_action(fight, cry, Moment(side.fighters[0], side, enemy, 1))   # one card left: not enough
        self.assertEqual(([f.name for f in side.hand], len(side.fighters)), (["H1"], 2))


class BuffFilterTests(unittest.TestCase):
    """R19 group 4: buffs for minions with a keyword / an odd or even tier; auras for low tiers only."""

    def test_buff_only_minions_with_a_keyword(self):
        """Catches: the filter ignored, applied to the wrong keyword, or a minion without it buffed."""
        shielded = mk("S", 1, 1, keywords=[V.DIVINE_SHIELD])
        fight = battle([shielded, mk("P", 1, 1), mk("T", 1, 1, keywords=[V.TAUNT])], [mk("Foe", 0, 30)])
        side, enemy = fight.sides
        effect = fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS, attack=2, health=3, with_keyword=V.DIVINE_SHIELD)
        validate_effect(effect)
        run_action(fight, effect, Moment(side.fighters[1], side, enemy, 2))
        self.assertEqual([(f.attack, f.health) for f in side.fighters], [(3, 4), (1, 1), (1, 1)])
        self.assertIn("with divine shield", describe_effect(effect))
        with self.assertRaisesRegex(DataError, "keyword"):
            validate_effect(fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS, attack=1, health=1, with_keyword="shiny"))

    def test_buff_only_odd_or_even_tier_minions(self):
        """Catches: odd and even swapped, tier 0 / a wrong tier counted, a bad word accepted."""
        fight = battle([mk("T1", 1, 1, tier=1), mk("T2", 1, 1, tier=2), mk("T3", 1, 1, tier=3), mk("T4", 1, 1, tier=4)],
                       [mk("Foe", 0, 30)])
        side, enemy = fight.sides
        for parity, expected in (("odd", [2, 1, 2, 1]), ("even", [2, 2, 2, 2])):
            effect = fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS, attack=1, health=0, tier_parity=parity)
            validate_effect(effect)
            run_action(fight, effect, Moment(side.fighters[0], side, enemy, 1))
            self.assertEqual([f.attack for f in side.fighters], expected, parity)
        with self.assertRaisesRegex(DataError, "odd"):
            validate_effect(fx(V.START_OF_COMBAT, V.BUFF, target=V.ALL_FRIENDS, attack=1, health=0, tier_parity="third"))

    def test_aura_for_low_tiers_only(self):
        """Catches: the tier limit ignored for newcomers, an off-by-one at the limit, a limit on a bad tier."""
        aura = fx(V.ALWAYS, V.AURA_ATTACK, attack=7, health=5, max_tier=3)
        trinket = PlayerCard("Keychain", V.TRINKET, [aura])
        validate_player_card(trinket)
        with self.assertRaises(DataError):
            validate_effect(fx(V.ALWAYS, V.AURA_ATTACK, attack=7, max_tier=9))
        fight = player_battle([mk("Low", 1, 1, tier=3)], [mk("Foe", 0, 30)], [trinket])
        side, enemy = fight.sides
        fight.summon_into(side, enemy, 1, [fight.new_fighter(mk("Mid", 1, 1, tier=3)), fight.new_fighter(mk("High", 1, 1, tier=4))])
        self.assertEqual([(f.name, f.attack, f.health) for f in side.fighters], [("Low", 1, 1), ("Mid", 8, 6), ("High", 1, 1)])
