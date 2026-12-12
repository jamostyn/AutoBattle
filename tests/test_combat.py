"""Combat rules. Each test says which mistake in combat.py it would catch."""

import unittest

from autobattle import vocabulary as V
from autobattle.combat import Battle, Side, make_fighter
from autobattle.models import Warband, Slot

from .helpers import SEEDS, attack_lines, battle, mk


def winners(side_a, side_b, **kwargs):
    """The set of winners across all seeds (one value means it never varies)."""
    return {battle(side_a, side_b, seed, **kwargs).run().winner for seed in SEEDS}


class OutcomeTests(unittest.TestCase):
    def test_winner_damage_is_tier_plus_survivor_tiers(self):
        """Catches: damage that forgets the player's tier or the survivors' tiers."""
        result = battle([mk("Big", 5, 5, tier=3)], [mk("Small", 1, 1)], tier_a=4).run()
        self.assertEqual((result.winner, result.damage), ("A", 7))

    def test_both_boards_dying_is_a_tie(self):
        """Catches: calling a winner when the last two minions kill each other."""
        self.assertEqual(winners([mk("X", 3, 2)], [mk("Y", 2, 3)]), {None})

    def test_no_attack_on_either_side_ends_as_tie(self):
        """Catches: a battle that never ends when nobody can attack."""
        self.assertIsNone(battle([mk("X", 0, 5)], [mk("Y", 0, 5)]).run().winner)

    def test_endless_resummon_is_stopped_and_tied(self):
        """Catches: a hang when a 0-attack minion re-summons itself forever."""
        loop = mk("Loop", 0, 1, effects=[
            {"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Loop", "count": 1}])
        self.assertIsNone(battle([loop], [mk("E", 1, 5)]).run().winner)

    def test_slot_stats_replace_minion_stats(self):
        """Catches: ignoring the buffed attack/health set on a warband slot."""
        weak, strong = mk("X", 1, 1), mk("Y", 9, 9)
        fight = Battle({"X": weak, "Y": strong},
                       Warband("A", 1, [Slot("X", attack=10, health=10)]),
                       Warband("B", 1, [Slot("Y")]))
        self.assertEqual(fight.run().winner, "A")


class AttackOrderTests(unittest.TestCase):
    def test_fuller_board_attacks_first(self):
        """Catches: picking the first attacker at random when boards differ in size."""
        for seed in SEEDS:
            result = battle([mk("X", 1, 9), mk("Y", 1, 9)], [mk("Z", 1, 9)], seed).run()
            self.assertTrue(attack_lines(result)[0].startswith("A:"))

    def test_attackers_go_left_to_right(self):
        """Catches: the same minion attacking every turn instead of taking turns."""
        result = battle([mk("First", 1, 9), mk("Second", 1, 9)], [mk("Wall", 0, 50)]).run()
        names = [line.split()[1] for line in attack_lines(result)[:4]]
        self.assertEqual(names, ["First", "Second", "First", "Second"])


class KeywordTests(unittest.TestCase):
    def test_taunt_is_attacked_first(self):
        """Catches: attacks landing on a non-taunt minion while a taunt stands."""
        for seed in SEEDS:
            result = battle([mk("Hitter", 1, 50)],
                            [mk("Wall", 0, 5), mk("Guard", 0, 5, keywords=[V.TAUNT])], seed).run()
            self.assertIn("attacks Guard", attack_lines(result)[0])

    def test_stealth_is_not_attacked(self):
        """Catches: a stealthed minion being picked as a target."""
        for seed in SEEDS:
            result = battle([mk("Hitter", 1, 50)],
                            [mk("Sneak", 0, 5, keywords=[V.STEALTH]), mk("Plain", 0, 5)], seed).run()
            self.assertIn("attacks Plain", attack_lines(result)[0])

    def test_divine_shield_blocks_exactly_one_hit(self):
        """Catches: a shield that blocks nothing (B would win) or never wears off (A would win)."""
        self.assertEqual(winners([mk("S", 1, 1, keywords=[V.DIVINE_SHIELD])], [mk("E", 1, 2)]), {None})

    def test_poisonous_kills_whatever_it_damages(self):
        """Catches: poison ignored, so the 100-health minion survives and B wins."""
        self.assertEqual(winners([mk("P", 1, 1, keywords=[V.POISONOUS])], [mk("Big", 1, 100)]), {None})

    def test_venomous_works_once(self):
        """Catches: venomous never wearing off (A would kill both big minions and win)."""
        self.assertEqual(winners([mk("Ven", 1, 3, keywords=[V.VENOMOUS])],
                                 [mk("B1", 1, 100), mk("B2", 1, 100)]), {"B"})

    def test_windfury_attacks_twice_in_one_turn(self):
        """Catches: windfury minions attacking only once per turn."""
        result = battle([mk("Wind", 1, 10, keywords=[V.WINDFURY]), mk("Pad", 0, 1)],
                        [mk("E", 1, 10)]).run()
        self.assertEqual([line[0] for line in attack_lines(result)[:3]], ["A", "A", "B"])

    def test_reborn_returns_once_with_one_health(self):
        """Catches: no reborn (B would win) or reborn repeating forever (A would win)."""
        self.assertEqual(winners([mk("R", 1, 1, keywords=[V.REBORN])], [mk("E", 1, 2)]), {None})

    def _hits_to_kill(self, health):
        """Attacks a 9-attack minion needs to kill a resilient wall with this health."""
        result = battle([mk("Hitter", 9, 100)], [mk("Wall", 0, health, keywords=[V.RESILIENT])]).run()
        return len(attack_lines(result))

    def test_resilient_halves_damage_rounding_up(self):
        """Catches: no halving (9 damage kills 9 health in 1 hit) or rounding down (4 leaves 5 health alive)."""
        self.assertEqual((self._hits_to_kill(9), self._hits_to_kill(5)), (2, 1))

    def test_resilient_attacker_takes_full_strike_back(self):
        """Catches: resilient halving the damage it takes when it is the one attacking."""
        for seed in SEEDS:
            result = battle([mk("Res", 1, 9, keywords=[V.RESILIENT])], [mk("Big", 9, 100)], seed).run()
            lines = attack_lines(result)
            if lines[0].startswith("A:"):
                self.assertEqual(len(lines), 1)

    def test_resilient_softens_cleave_splash(self):
        """Catches: resilient only halving the hit on the attacked minion (6 splash would kill 5 health)."""
        result = battle([mk("Axe", 6, 100, keywords=[V.CLEAVE])],
                        [mk("Side", 0, 5, keywords=[V.RESILIENT]), mk("Mid", 0, 1, keywords=[V.TAUNT])]).run()
        self.assertEqual(len(attack_lines(result)), 2)

    def test_replay_hooks_choose_first_side_and_target(self):
        """Catches: attack order or target picked around the two hooks a replay overrides."""
        class Forced(Battle):
            def _first_side(self):
                return 1  # B, though A has the fuller board
            def _pick_target(self, attacker, candidates):
                return candidates[-1]
        minions = {n: mk(n, 1, 50) for n in ("One", "Two", "Foe")}
        a = Warband("A", 1, [Slot("One"), Slot("Two")])
        b = Warband("B", 1, [Slot("Foe")])
        lines = attack_lines(Forced(minions, a, b, keep_log=True).run())
        self.assertTrue(lines[0].startswith("B: Foe") and " attacks Two" in lines[0], lines[0])
        self.assertTrue(lines[1].startswith("A: One") and " attacks Foe" in lines[1], lines[1])

    def test_resilient_twice_halves_two_times(self):
        """Catches: resilient-twice halving once (45 -> 23) instead of twice (45 -> 23 -> 12)."""
        fight = battle([mk("Res", 0, 50, keywords=[V.RESILIENT, V.RESILIENT_TWICE])], [mk("E", 0, 9)])
        res = fight.sides[0].fighters[0]
        fight.deal(None, res, 45)
        self.assertEqual(res.health, 38)

    def test_resilient_halves_effect_damage(self):
        """Catches: effect damage skipping resilient (seen halved in real games during an attack)."""
        fight = battle([mk("Res", 0, 9, keywords=[V.RESILIENT])], [mk("E", 0, 9)])
        res = fight.sides[0].fighters[0]
        fight.deal(None, res, 9)
        self.assertEqual(res.health, 4)

    def test_cleave_hits_both_neighbours(self):
        """Catches: cleave damaging only the target (three attacks needed instead of one)."""
        result = battle([mk("Axe", 5, 100, keywords=[V.CLEAVE])],
                        [mk("X", 0, 5), mk("Mid", 0, 5, keywords=[V.TAUNT]), mk("Z", 0, 5)]).run()
        self.assertEqual((result.winner, len(attack_lines(result))), ("A", 1))


class EffectTests(unittest.TestCase):
    def test_deathrattle_summons_fight_on(self):
        """Catches: deathrattle summons not appearing (A would lose instead of winning for 2)."""
        nest = mk("Nest", 0, 1, effects=[
            {"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Tok", "count": 2}])
        for seed in SEEDS:
            result = battle([nest], [mk("E", 1, 1)], seed, extra=[mk("Tok", 1, 1)]).run()
            self.assertEqual((result.winner, result.damage), ("A", 2))

    def test_start_of_combat_damage_lands_before_attacks(self):
        """Catches: start-of-combat effects never firing."""
        boom = mk("Boom", 0, 1, tier=2, effects=[
            {"trigger": V.START_OF_COMBAT, "action": V.DAMAGE, "target": V.ALL_ENEMIES, "amount": 1}])
        result = battle([boom], [mk("E", 1, 1), mk("F", 1, 1)]).run()
        self.assertEqual((result.winner, result.damage, attack_lines(result)), ("A", 3, []))

    def test_buff_respects_type_filter(self):
        """Catches: a type-limited buff landing on minions of other types."""
        chief = mk("Chief", 0, 1, effects=[{
            "trigger": V.START_OF_COMBAT, "action": V.BUFF, "target": V.ALL_FRIENDS,
            "type": "Beast", "attack": 2, "health": 3}])
        fight = battle([chief, mk("Cat", 0, 1, types=["Beast"]), mk("Rock", 0, 1)], [mk("E", 0, 2)])
        fight.run()
        stats = {f.name: (f.attack, f.health) for f in fight.sides[0].fighters}
        self.assertEqual(stats, {"Chief": (0, 1), "Cat": (2, 4), "Rock": (0, 1)})


class BoardTests(unittest.TestCase):
    def _side(self, count):
        return Side("A", 1, [make_fighter(mk(f"M{i}", 1, 1)) for i in range(count)])

    def test_summons_past_board_size_are_lost(self):
        """Catches: a board growing past its size limit."""
        side = self._side(V.BOARD_SIZE - 1)
        placed = side.insert(2, [make_fighter(mk("New", 1, 1)) for _ in range(3)])
        self.assertEqual((len(placed), len(side.fighters), side.fighters[2].name),
                         (1, V.BOARD_SIZE, "New"))

    def test_next_attacker_survives_removals_and_summons_to_its_left(self):
        """Catches: a minion skipped or attacking twice after the board shifts."""
        side = self._side(4)
        side.next_idx = 2
        upcoming = side.fighters[2]
        side.remove(side.fighters[0])
        self.assertIs(side.fighters[side.next_idx], upcoming)
        side.insert(0, [make_fighter(mk("New", 1, 1))])
        self.assertIs(side.fighters[side.next_idx], upcoming)


    def test_summons_into_the_spot_just_left_of_the_next_attacker_go_before_it(self):
        """Catches: newcomers stealing the turn when the minion just left of
        the next attacker dies and they fill its spot (log: the old minion
        attacked), or the dying attacker's own summons losing its turn."""
        side = self._side(4)
        side.next_idx, side.pointer_on_minion = 2, True
        upcoming = side.fighters[2]
        side.insert(side.remove(side.fighters[1]), [make_fighter(mk("New", 1, 1)) for _ in range(2)])
        self.assertIs(side.fighters[side.next_idx], upcoming)
        side.remove(upcoming)  # the next attacker dies: its summons attack next
        side.insert(side.next_idx, [make_fighter(mk("Heir", 1, 1))])
        self.assertEqual(side.fighters[side.next_idx].name, "Heir")
        side.pointer_on_minion = False  # the spot right of a surviving attacker
        side.insert(side.remove(side.fighters[side.next_idx - 1]), [make_fighter(mk("Late", 1, 1))])
        self.assertEqual(side.fighters[side.next_idx].name, "Late")

    def test_a_surviving_attackers_later_summons_attack_next(self):
        """Catches: the turn bound to the minion right of an attacker that
        lived, so the attacker's summons, when it dies later, wait a turn."""
        rattle = {"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Pup", "count": 1}
        fight = battle([mk("X", 1, 5, effects=[rattle]), mk("Y", 1, 1)], [mk("T", 0, 20)],
                       extra=[mk("Pup", 1, 1)])
        side, enemy = fight.sides
        fight._take_turn(side, enemy)
        side.fighters[0].health = 0
        fight._resolve_deaths(side, enemy)
        self.assertEqual(fight._next_attacker(side).name, "Pup")

    def test_after_the_next_attacker_dies_the_minion_sliding_in_keeps_the_turn(self):
        """Catches: summons from a later death just to its left stealing the
        turn from the minion that slid into the dead attacker's spot."""
        fight = battle([mk("A", 1, 1), mk("B", 1, 1), mk("C", 1, 1)], [mk("Z", 1, 1)])
        side = fight.sides[0]
        side.next_idx = side.fighters.index(side.fighters[1])
        side.pointer_on_minion = True
        survivor = side.fighters[2]
        side.fighters[1].health = 0
        fight._resolve_deaths(side, fight.sides[1])
        side.insert(side.remove(side.fighters[0]), [make_fighter(mk("New", 1, 1))])
        self.assertIs(side.fighters[side.next_idx], survivor)


if __name__ == "__main__":
    unittest.main()


class StepDriverTests(unittest.TestCase):
    def test_deep_steps_keep_order_values_and_cleanup_without_deep_calls(self):
        """Catches: steps run out of order, a value not handed back, a finally block skipped when an
        error passes through, or nesting that grows Python's own stack (100,000 deep here)."""
        from autobattle.steps import drive, stepped
        seen = []

        def nest(depth):
            seen.append(depth)
            if depth == 0:
                return 0
            below = yield nest(depth - 1)
            got = yield 5                     # a plain value comes straight back
            return below + got

        self.assertEqual(drive(nest(100_000)), 500_000)
        self.assertEqual(seen[:3], [100_000, 99_999, 99_998])
        cleaned = []

        def failing(depth):
            try:
                if depth == 0:
                    raise ValueError("deep")
                yield failing(depth - 1)
            finally:
                cleaned.append(depth)

        with self.assertRaises(ValueError):
            drive(failing(3))
        self.assertEqual(cleaned, [0, 1, 2, 3])
        self.assertEqual(stepped(nest)(2), 10)
        self.assertEqual(drive(7), 7)

    def test_a_subclass_must_change_the_step_not_the_plain_method(self):
        """Catches: an override of a plain chain method being silently skipped by the engine."""
        with self.assertRaises(TypeError):
            type("Bad", (Battle,), {"_attack": lambda self, *a: None})
