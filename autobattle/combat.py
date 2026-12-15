"""Plays out one battle between two warbands: turn order, attacks, deaths, and
when each effect fires. What effects do is in actions.py. Rules: docs/COMBAT_RULES.md."""

import random
from dataclasses import dataclass, field, replace

from . import vocabulary as V
from .actions import Moment, Stalled, in_group, run_action_steps
from .auras import refresh_auras
from .models import DataError, Minion, describe_effect
from .steps import drive, plain


@dataclass(eq=False)  # eq=False: two identical minions are still two fighters
class Fighter:
    """A live copy of a minion inside one battle."""
    template: Minion
    attack: int
    health: int
    keywords: set
    doomed: bool = False  # damaged by poison: dies whatever its health
    avenge_seen: dict = field(default_factory=dict)  # effect index -> friendly deaths counted
    runs: dict = field(default_factory=dict)         # effect index -> times run this combat
    waiting: dict = field(default_factory=dict)      # effect index -> summons still owed (V.HAS_SPACE)
    values: list = field(default_factory=list)       # its counters (V.COUNTERS)
    # Effects from cards attached to it (magnetized cards, enchantments):
    # (effect, that card's counters) pairs, run as if they were its own.
    attached_effects: list = field(default_factory=list)
    damage: int = 0  # damage taken this combat: health + damage = its max health
    killed_by: object = None  # the fighter whose hit killed it (None: an effect or not dead)
    left_at: tuple = None     # (side, position) it was removed from when it died
    fresh: bool = False       # summoned from its card: gets the side's "this game" bonuses once placed
    aura: int = 0             # attack it has from auras right now (V.AURA_ACTIONS; auras.py)
    aura_health: int = 0      # health it has from auras right now
    shield_hits: int = 0      # extra hits its divine shield takes before breaking (V.EXTRA_HITS)
    card: object = None       # its card as in the library when the template was changed for this fight (V.ALL_TYPES)

    @property
    def own_card(self):
        """The card a new minion made from this one starts from (reborn, summoned back): its attached cards stay behind."""
        return self.card or self.template

    @property
    def bare_stats(self):
        """(attack, health) without what auras give right now: what a copy starts with."""
        return self.attack - self.aura, (max(self.health - self.aura_health, 1) if self.aura_health else self.health)

    @property
    def effects(self):
        """(effect, counters) pairs: its own effects, then attached ones."""
        return [(e, self.values) for e in self.template.effects] + self.attached_effects

    @property
    def name(self):
        return self.template.name

    @property
    def alive(self):
        return self.health > 0 and not self.doomed

    def __post_init__(self):
        self.peak_attack, self.peak_health = self.attack, self.health + self.damage

    def __setattr__(self, name, value):
        # Keep the highest attack and max health it has had ("its maximum
        # stats"; the game's numbers matched these in 6 of 8 logged gifts),
        # without what auras give (a copy gets its own auras).
        object.__setattr__(self, name, value)
        if name in ("attack", "health", "damage") and "peak_health" in self.__dict__:
            object.__setattr__(self, "peak_attack", max(self.peak_attack, self.attack - self.aura))
            object.__setattr__(self, "peak_health", max(self.peak_health, self.health + self.damage - self.aura_health))

    def __str__(self):
        return f"{self.name} {self.attack}/{self.health}"


def make_fighter(template, attack=None, health=None, keywords=None, values=None):
    return Fighter(
        template=template,
        attack=template.attack if attack is None else attack,
        health=template.health if health is None else health,
        keywords=set(template.keywords if keywords is None else keywords),
        values=list(values or []),
    )


def _types_named(minions, player_cards):
    """Every minion type this battle can ask about: the minions' own and any an effect names."""
    effects = [e for m in minions.values() for e in m.effects] + [e for c in player_cards.values() for e in c.effects]
    named = [e.get(key) for e in effects for key in ("type", "event_type", "group")]
    named = [t for t in named if isinstance(t, str) and t and t != V.EVERY_MINION and t not in minions]  # groups may name a minion
    return list(dict.fromkeys([t for m in minions.values() for t in m.types] + named))


def _type_matches(effect, event):
    """True unless the effect counts only one friendly type and the event
    minion is not of it."""
    wanted = effect.get("event_type")
    return not wanted or (event is not None and in_group(event.template, wanted))


def _avenge_needed(effect, values):
    """Deaths an avenge effect needs: its counter's 'X left' if it reads one
    (and the owner has it, above 0), else avenge X."""
    counter = effect.get(V.AVENGE_COUNTER)
    if counter and counter <= len(values) and values[counter - 1] > 0:
        return values[counter - 1]
    return effect["avenge"]


@dataclass(eq=False)
class PlayerOwner:
    """A player card (hero power, trinket, ...) taking part in one battle.
    It owns effects like a minion does, but is never on the board."""
    card: object                                   # models.PlayerCard
    values: list = field(default_factory=list)     # its counters (V.COUNTERS)
    avenge_seen: dict = field(default_factory=dict)
    runs: dict = field(default_factory=dict)       # effect index -> times run this combat
    waiting: dict = field(default_factory=dict)    # effect index -> summons still owed (V.HAS_SPACE)
    keywords: set = field(default_factory=set)     # always empty; lets targeting code treat it like a minion
    alive = True

    @property
    def name(self):
        return self.card.name

    @property
    def effects(self):
        """(effect, counters) pairs, as for a Fighter."""
        return [(e, self.values) for e in self.card.effects]


@dataclass
class Side:
    """One player's board during a battle."""
    label: str
    tier: int
    fighters: list = field(default_factory=list)
    next_idx: int = 0  # position of the minion whose turn to attack comes next
    # Whether newcomers placed exactly at next_idx go before the next attacker
    # (True) or take its turn (False). Checked against the owner's logs:
    # - after a minion attacks and lives, the turn belongs to the spot right
    #   of it: if it later dies, its summons attack next (log: 1 of 1);
    # - if the next attacker dies, its summons attack next; once that death is
    #   handled, the minion now in that spot keeps the turn, and summons from
    #   a death just left of it go before it (log: 2 of 2).
    pointer_on_minion: bool = False
    pointer_emptied: bool = False  # the next attacker died; rebind once that death is handled
    players: list = field(default_factory=list)  # PlayerOwner: this side's player cards
    hand: list = field(default_factory=list)     # Fighters in the hand: never fight
    dead: list = field(default_factory=list)     # its minions that died this combat, in order
    gem_attack: int = V.GEM_BASE[0]  # what one gem gives now (grows with GEM_BONUS effects)
    gem_health: int = V.GEM_BASE[1]
    game_bonus: dict = field(default_factory=dict)  # group -> [attack, health] this game (V.GAME_BUFF)
    spell_attack: int = 0   # extra +attack/+health tavern spells give this game (V.TAVERN_SPELL)
    spell_health: int = 0
    hero_health: int | None = None  # the hero's health left, armor not counted (None: unknown)
    hero_damage: int = 0            # damage the hero has taken this game

    def remove(self, fighter):
        """Take a fighter off the board; returns where it stood."""
        position = self.fighters.index(fighter)
        del self.fighters[position]
        if position < self.next_idx:
            self.next_idx -= 1  # keep pointing at the same next attacker
        elif position == self.next_idx:
            self.pointer_on_minion, self.pointer_emptied = False, True  # its spot is empty
        refresh_auras(self)
        return position

    def insert(self, position, newcomers):
        """Put newcomers at position; any that do not fit are lost.
        Returns the list of those placed."""
        room = V.BOARD_SIZE - len(self.fighters)
        placed = newcomers[:max(room, 0)]
        self.fighters[position:position] = placed
        if position < self.next_idx or (position == self.next_idx and self.pointer_on_minion):
            self.next_idx += len(placed)
        refresh_auras(self)
        return placed


# Battle's methods that can set off more effects: each is a step (`<name>_steps`, a generator run by
# steps.drive) plus a plain version of the same name for callers outside a chain.
CHAIN_STEPS = ("summon_into", "run_deathrattles", "run_battlecries", "keyword_gained", "stats_gained", "gem_played",
               "card_gotten",
               "_play", "_start_of_combat", "_take_turn", "_swings", "attack_now", "_attack", "_resolve_deaths",
               "_count_avenge", "_check_space", "_fire_own", "_fire_friends", "_fire_player", "_run_or_owe",
               "_run_effect", "_drain")


@dataclass
class Result:
    winner: str | None   # "A", "B", or None for a tie
    damage: int          # damage the winner deals to the loser's hero
    log: list            # play-by-play lines (empty unless asked for)
    capped: bool = False  # a chain of effects had more than V.MAX_CHAIN_SUMMONS summoning effects: the rest were cut
    error: str = ""       # the battle stopped on a program error (not scored: see simulate.Stats.errors)


class Battle:
    def __init_subclass__(cls, **kwargs):
        """A subclass changes a chain step through its *_steps name: the engine never calls the plain one."""
        super().__init_subclass__(**kwargs)
        for name in CHAIN_STEPS:
            if name in cls.__dict__:
                raise TypeError(f"{cls.__name__} overrides {name}; override {name}_steps instead (steps.py).")

    def __init__(self, minions, warband_a, warband_b, rng=None, keep_log=False, scripts=None,
                 player_cards=None, damage_cap=None):
        """minions: name -> Minion, used for the warbands and for summons.
        scripts: name -> custom.Script, for custom effects.
        player_cards: name -> PlayerCard, for warband extras linked to one."""
        self.minions = minions
        self.scripts = scripts or {}
        self.player_cards = player_cards or {}
        self.rng = rng or random.Random()
        self.keep_log = keep_log
        self.damage_cap = damage_cap   # the most damage the winner can deal (None: no limit)
        self._striker = None  # the attacker while it takes the defender's hit back
        self.log = []
        self.effect_runs = 0
        self._pending = []    # damage / shield events waiting to fire
        self.gotten = {}  # id(owner) -> minions its get_random put in the hand
        self.summoned_from_hand = set()  # id() of hand minions summoned this combat: not picked again
        self.last_targets = {}  # id(owner) -> minions its last targeted or summoning effect picked
        self.returning = []     # (side, copy, position, only_when_empty): destroyed minions coming back
        self._draining = False
        self._hold_space = False    # between the two swings of a windfury attack
        self.capped = False         # a summon chain went past V.MAX_CHAIN_SUMMONS and was cut
        self._chain_depth = 0       # how deep inside _run_effect we are
        self._chain_summons = 0     # summoning effects since the outermost effect began
        self.last_cut = False       # the last summon_into call was cut by the chain limit
        self.every_type = _types_named(minions, self.player_cards)   # what an all_types minion counts as
        self.sides = [self._make_side("A", warband_a), self._make_side("B", warband_b)]
        for side in self.sides:  # a warband's stats are as shown in the game: auras included
            refresh_auras(side, already_counted=True)
        # "This game" bonuses earned before this combat (player cards).
        for side in self.sides:
            for player in side.players:
                self._fire_player(V.GAME_SO_FAR, player, side, self.other(side))

    # --- Helpers used by actions.py and custom.py ---------------------------
    def template(self, name):
        try:
            return self.minions[name]
        except KeyError:
            raise DataError(f"Minion {name!r} is not in the library.") from None

    new_fighter = staticmethod(make_fighter)

    def note(self, text):
        if self.keep_log:
            self.log.append(text)

    def other(self, side):
        return self.sides[1] if side is self.sides[0] else self.sides[0]

    def side_of(self, fighter):
        return next((s for s in self.sides if fighter in s.fighters), None)

    def summon_into_steps(self, side, enemy, position, newcomers):
        """Place one summoning effect's minions, then tell their friends. Returns how many fit.
        Inside an effect, each call counts once toward the chain's allowance, however many
        minions it asks for; past the allowance the whole call is cut (last_cut says so)."""
        self.last_cut = False
        if self._chain_depth and newcomers:
            if self._chain_summons >= V.MAX_CHAIN_SUMMONS:
                self.capped = self.last_cut = True
                self.note(f"   Summon chain went past {V.MAX_CHAIN_SUMMONS} summoning effects: the rest were cut.")
                return 0
            self._chain_summons += 1
        placed = side.insert(position, newcomers)
        for new in placed:
            if new.fresh:  # from its card, not a copy: this game's bonuses apply
                for group, (attack, health) in side.game_bonus.items():
                    if in_group(new.template, group):
                        new.attack += attack
                        new.health += health
                new.fresh = False
            self.note(f"   {side.label}: {new} is summoned")
        for new in placed:
            yield self._fire_own_steps(V.SUMMONED, new, side, enemy)
            yield self._fire_friends_steps(V.FRIEND_SUMMONED, side, enemy, event=new, skip=new)
        extra = newcomers[len(placed):]
        if extra:  # "whenever you would summon an excess minion": once for this summoning effect
            yield self._fire_friends_steps(V.EXCESS_SUMMON, side, enemy, event=extra[0],
                               when=lambda effect: not effect.get(V.EACH_EXCESS))
            for one in extra:  # effects marked "for each that doesn't fit": once per extra minion
                yield self._fire_friends_steps(V.EXCESS_SUMMON, side, enemy, event=one,
                                   when=lambda effect: effect.get(V.EACH_EXCESS))
        return len(placed)

    @staticmethod
    def _extra_runs(side, action):
        """The biggest "extra times" count among the side's living minions and
        its player cards (an always-on rule; counts are not added together)."""
        owners = [f for f in side.fighters if f.alive] + list(side.players)
        return max((e["count"] for o in owners for e, _ in o.effects
                    if e["trigger"] == V.ALWAYS and e["action"] == action), default=0)

    @classmethod
    def deathrattle_runs(cls, side):
        """How many times each friendly deathrattle runs: once, plus the
        biggest "extra deathrattles" count among that side's living minions
        and player cards."""
        return 1 + cls._extra_runs(side, V.EXTRA_DEATHRATTLES)

    @classmethod
    def battlecry_runs(cls, side):
        """How many times each friendly battlecry runs when set off in combat."""
        return 1 + cls._extra_runs(side, V.EXTRA_BATTLECRIES)

    def run_deathrattles_steps(self, fighter, side):
        """Set off a living minion's deathrattles where it stands (its summons
        go to its right). Each still counts toward its per-combat limit."""
        if fighter not in side.fighters:
            return
        enemy = self.other(side)
        runs = 0
        for index, (effect, values) in enumerate(fighter.effects):
            if effect["trigger"] == V.DEATHRATTLE and fighter in side.fighters \
                    and self._may_run(fighter, index, effect, None):
                runs = self.deathrattle_runs(side)
                moment = Moment(fighter, side, enemy, 0, None, values)  # one for all runs: picks kept
                for _ in range(runs):
                    if fighter in side.fighters:
                        moment.position = side.fighters.index(fighter) + 1
                        yield self._run_effect_steps(effect, moment)
        for _ in range(runs):
            yield self._fire_friends_steps(V.FRIEND_DEATHRATTLE, side, enemy, event=fighter)

    def run_battlecries_steps(self, fighter, side):
        """Set off a living minion's battlecries (its summons go to its right).
        A battlecry never runs in combat on its own. Each run (extra ones from
        "battlecries trigger twice" too) then tells "after you trigger a
        battlecry" effects."""
        enemy = self.other(side)
        runs = 0
        for index, (effect, values) in enumerate(fighter.effects):
            if effect["trigger"] == V.BATTLECRY and fighter in side.fighters \
                    and self._may_run(fighter, index, effect, None):
                runs = self.battlecry_runs(side)
                for _ in range(runs):
                    if fighter in side.fighters:
                        yield self._run_effect_steps(effect, Moment(fighter, side, enemy, side.fighters.index(fighter) + 1,
                                                        None, values))
        for _ in range(runs):
            yield self._fire_friends_steps(V.FRIEND_BATTLECRY, side, enemy, event=fighter)

    def keyword_gained_steps(self, side, fighter):
        """A friendly minion just gained a bonus keyword it lacked."""
        yield self._fire_friends_steps(V.FRIEND_GAINS_KEYWORD, side, self.other(side), event=fighter)

    def stats_gained_steps(self, side, fighter, attack, health, cause):
        """A friendly minion just gained stats (buff, gem or "this game" buff;
        auras and summon-time stats do not count). Tells its friends if it
        gained Attack, tells it, and tells it when it crosses an "at least"
        Attack. cause: the trigger of the effect that gave them; an effect run
        by a trigger never sets that same trigger off again (no loops)."""
        enemy = self.other(side)
        if attack > 0 and cause != V.FRIEND_GAINS_ATTACK:
            yield self._fire_friends_steps(V.FRIEND_GAINS_ATTACK, side, enemy, event=fighter)
        if cause != V.GAINS_STATS:
            yield self._fire_own_steps(V.GAINS_STATS, fighter, side, enemy, gain=(attack, health))
        if attack > 0 and cause != V.REACHES_ATTACK:
            before = fighter.attack - attack
            yield self._fire_own_steps(V.REACHES_ATTACK, fighter, side, enemy,
                           when=lambda effect: before < effect["at_least"] <= fighter.attack)

    def gem_played_steps(self, side, target, source, cause):
        """A gem was played on a friendly minion: tell it ('whenever a gem is
        played on this') and its friends. An effect run by one of these
        triggers does not set the same trigger off again (no loops).
        cause: the trigger of the effect that played the gem."""
        enemy = self.other(side)
        if cause != V.GEM_PLAYED:
            yield self._fire_own_steps(V.GEM_PLAYED, target, side, enemy, event=source)
        if cause != V.FRIEND_GEM_PLAYED:
            yield self._fire_friends_steps(V.FRIEND_GEM_PLAYED, side, enemy, event=target)

    def card_gotten_steps(self, side):
        """A card came to this side's hand."""
        yield self._fire_friends_steps(V.CARD_TO_HAND, side, self.other(side))

    def deal(self, source, victim, amount):
        """Damage one fighter. source is None for damage from an effect
        (never poisonous). Damage and shield events fire once the current
        hit or effect is finished, so simultaneous hits stay simultaneous."""
        if amount <= 0 or not victim.alive:
            return
        # Resilient halves (rounded up) every hit except the one a minion takes
        # back while it attacks (the owner's logs, 2026-12-09: halved 14/14 when
        # attacked, 2/2 for effect damage during an attack, 0/5 when attacking).
        # A golden resilient minion was seen halving twice (45 -> 23 -> 12, 2 of 2 hits).
        if victim is not self._striker:
            halvings = 2 if V.RESILIENT_TWICE in victim.keywords else int(V.RESILIENT in victim.keywords)
            for _ in range(halvings):
                amount = (amount + 1) // 2
        side = self.side_of(victim)
        if V.DIVINE_SHIELD in victim.keywords and victim.shield_hits > 0:
            victim.shield_hits -= 1  # the shield holds: no damage, not lost (log: 1 of 1)
            self.note(f"   {victim.name}'s divine shield holds ({victim.shield_hits} more)")
            return
        if V.DIVINE_SHIELD in victim.keywords:
            victim.keywords.discard(V.DIVINE_SHIELD)
            self.note(f"   {victim.name} loses its divine shield")
            self._pending.append((V.FRIEND_LOSES_SHIELD, victim, side, None, amount))
            return
        victim.health -= amount
        victim.damage += amount
        self._pending.append((V.WHEN_DAMAGED, victim, side, source, amount))
        if source is None:
            return
        self._pending.append((V.FRIEND_DEALS_DAMAGE, source, self.side_of(source), victim, amount))
        if V.POISONOUS in source.keywords:
            victim.doomed = True
        elif V.VENOMOUS in source.keywords:
            victim.doomed = True
            source.keywords.discard(V.VENOMOUS)
        if not victim.alive and victim.killed_by is None:
            victim.killed_by = source

    def _from_slot(self, slot):
        fighter = make_fighter(self.template(slot.minion), slot.attack, slot.health,
                               slot.keywords, slot.values)
        # Attached cards linked to a library card bring its effects, once
        # per identical copy. Unlinked ones are buffs already in the stats.
        for entry in slot.attached or []:
            copied = self.minions.get(entry.get("copies"))
            if copied is not None:  # a copy of another minion's deathrattles
                for _ in range(entry.get("count", 1)):
                    fighter.attached_effects += [(e, []) for e in copied.effects if e["trigger"] == V.DEATHRATTLE]
            card = self.player_cards.get(entry.get("player_card"))
            if card is not None:
                for _ in range(entry.get("count", 1)):
                    # One counter list per copy, shared by that copy's effects
                    # (so "improve this" reaches its other effects).
                    values = list(entry.get("values", []))
                    fighter.attached_effects += [(e, values) for e in card.effects]
        if any(e["trigger"] == V.ALWAYS and e["action"] == V.ALL_TYPES for e, _ in fighter.effects):
            fighter.card, fighter.template = fighter.template, replace(fighter.template, types=list(self.every_type))
        return fighter

    @staticmethod
    def copy_fighter(fighter):
        """A fresh fighter with the same stats, keywords, counters and attached effects."""
        attack, health = fighter.bare_stats
        copy = make_fighter(fighter.template, attack, health, fighter.keywords, fighter.values)
        copy.card = fighter.card
        # Own counter lists for the copy (its growth must not change the
        # original), still shared between effects of the same attached card.
        fresh = {}
        copy.attached_effects = [(e, fresh.setdefault(id(values), list(values)))
                                 for e, values in fighter.attached_effects]
        return copy

    def _make_side(self, label, warband):
        fighters = [self._from_slot(slot) for slot in warband.slots]
        hand = [self._from_slot(slot) for slot in warband.hand]
        # Extras not linked to a library player card have no known effects: skipped.
        players = [PlayerOwner(self.player_cards[e["player_card"]], list(e.get("values", [])))
                   for e in warband.extras if e.get("player_card") in self.player_cards]
        extra_attack, extra_health = warband.gems or (0, 0)
        spell_attack, spell_health = warband.spell_bonus or (0, 0)
        return Side(label=label, tier=warband.tier, fighters=fighters[:V.BOARD_SIZE],
                    players=players, hand=hand[:V.HAND_SIZE], gem_attack=V.GEM_BASE[0] + extra_attack,
                    gem_health=V.GEM_BASE[1] + extra_health, spell_attack=spell_attack,
                    spell_health=spell_health, hero_health=warband.hero_health,
                    hero_damage=warband.hero_damage or 0)

    # --- The battle ---------------------------------------------------------
    def run(self):
        """Play the battle. Effects that keep setting each other off (V.MAX_EFFECT_RUNS) end it as a tie;
        a data problem (DataError) is raised; any other error ends it unscored, with Result.error set."""
        try:
            result = drive(self._play_steps())
        except Stalled:
            self.note("Battle stopped: effects kept setting each other off. Scored as a tie.")
            result = Result(None, 0, self.log)
        except DataError:
            raise
        except Exception as err:  # a mistake in the program: never passed off as a tie
            self.note(f"Battle stopped by a program error: {err!r}")
            result = Result(None, 0, self.log, error=f"{type(err).__name__}: {err}")
        result.capped = self.capped
        return result

    def _play_steps(self):
        a, b = self.sides
        yield self._start_of_combat_steps()
        # The fuller board attacks first; equal boards flip a coin.
        first = self._first_side()
        for turn in range(V.MAX_TURNS):
            if not a.fighters or not b.fighters:
                break
            if not any(f.attack > 0 for side in self.sides for f in side.fighters):
                break  # nobody left who can attack: tie
            side = self.sides[(first + turn) % 2]
            yield self._take_turn_steps(side, self.other(side))
        return self._result()

    def _first_side(self):
        """Index of the side that attacks first: the fuller board; equal boards
        flip a coin. A replay of a logged combat overrides this."""
        a, b = self.sides
        if len(a.fighters) != len(b.fighters):
            return 0 if len(a.fighters) > len(b.fighters) else 1
        return self.rng.randrange(2)

    def _pick_target(self, attacker, candidates):
        """The minion an attack hits, from those it may hit. A replay of a
        logged combat overrides this."""
        return self.rng.choice(candidates)

    # --- Random choices --------------------------------------------------
    # Every random choice an effect makes goes through these three, so a
    # replay of a logged combat can steer each one to what the game did.
    def choose(self, options):
        """One option at random."""
        return self.rng.choice(options)

    def choose_many(self, options, count):
        """Up to count different options at random, in the order picked."""
        return self.rng.sample(options, min(count, len(options)))

    def distribute(self, points, options):
        """Hand out points one at a time to random options; how many each got."""
        counts = [0] * len(options)
        for _ in range(points):
            counts[options.index(self.rng.choice(options))] += 1
        return counts

    def _start_of_combat_steps(self):
        order = list(self.sides)
        if self.choose([0, 1]):  # which side's start-of-combat effects go first
            order.reverse()
        # Minions that were there from the start (log: one brought back meanwhile did not run its own).
        there = {id(side): list(side.fighters) for side in order}
        # Both sides' player cards (e.g. a hero power), and minions' effects marked "first" (a hero power acting
        # through a card on a minion) with their deaths, before any minion's Start of Combat (logs: in 13 fights
        # only hero powers and hidden rules acted before the other side's hero power).
        for side in order:
            for player in side.players:
                yield self._fire_player_steps(V.START_OF_COMBAT, player, side, self.other(side))
            if any(e.get(V.FIRST) for fighter in there[id(side)] for e, _ in fighter.effects):
                for fighter in there[id(side)]:
                    yield self._fire_own_steps(V.START_OF_COMBAT, fighter, side, self.other(side),
                                               when=lambda effect: effect.get(V.FIRST))
                yield self._resolve_deaths_steps(side, self.other(side))
        for side in order:
            # Then minions left to right.
            for fighter in there[id(side)]:
                yield self._fire_own_steps(V.START_OF_COMBAT, fighter, side, self.other(side),
                                           when=lambda effect: not effect.get(V.FIRST))
            # Then minions in the hand, left to right (assumed after the board).
            # Something they summon goes on the right end.
            for fighter in list(side.hand):
                for index, (effect, values) in enumerate(fighter.effects):
                    if effect["trigger"] == V.IN_HAND_START and self._may_run(fighter, index, effect, None):
                        yield self._run_effect_steps(effect, Moment(fighter, side, self.other(side),
                                                        len(side.fighters), None, values))
        yield self._resolve_deaths_steps(order[0], order[1])

    def _take_turn_steps(self, side, enemy):
        attacker = self._next_attacker(side)
        if attacker is None:
            return
        yield self._swings_steps(attacker, side, enemy)
        if attacker in side.fighters:
            side.next_idx = side.fighters.index(attacker) + 1
            side.pointer_on_minion = False  # the spot right of the attacker

    def _next_attacker(self, side):
        """Next minion in line, left to right, skipping 0-attack minions."""
        count = len(side.fighters)
        start = side.next_idx % count
        for offset in range(count):
            position = (start + offset) % count
            if side.fighters[position].attack > 0:
                side.next_idx, side.pointer_on_minion = position, True
                return side.fighters[position]
        return None

    def _swings_steps(self, attacker, side, enemy):
        """One attack, or two with windfury (stops if either side runs out).
        "Once you have space" effects wait until both swings are done (log, R86: a
        space made by the first swing was filled after the second, 1 of 1)."""
        swings = 2 if V.WINDFURY in attacker.keywords else 1
        outer = self._hold_space
        for left in reversed(range(swings)):
            if attacker not in side.fighters or not enemy.fighters:
                break
            self._hold_space = outer or left > 0
            yield self._attack_steps(attacker, side, enemy)
        self._hold_space = outer
        if swings > 1 and not outer:
            yield self._resolve_deaths_steps(side, enemy)

    def attack_now_steps(self, fighter, side, enemy):
        """An extra attack out of turn ("attacks immediately"; windfury swings
        twice, log: 1 of 1). Skipped if it is gone, has no attack, or there is
        nothing to hit."""
        if fighter.alive and fighter in side.fighters and enemy.fighters and fighter.attack > 0:
            yield self._swings_steps(fighter, side, enemy)

    def _attack_steps(self, attacker, side, enemy):
        # Only living enemies: an attack made while deaths are being handled
        # ("attacks immediately") must not hit one that is dead but not yet gone.
        living = [f for f in enemy.fighters if f.alive]
        if not living:
            return
        # Stealthed minions cannot be picked, unless every enemy is stealthed.
        pool = [f for f in living if V.STEALTH not in f.keywords] or living
        taunts = [f for f in pool if V.TAUNT in f.keywords]
        target = self._pick_target(attacker, taunts or pool)
        attacker.keywords.discard(V.STEALTH)
        self.note(f"{side.label}: {attacker} attacks {target}")
        yield self._fire_own_steps(V.ON_ATTACK, attacker, side, enemy, event=target)
        # Rally: before the hit, like "whenever this attacks" (checked in the owner's
        # logs 2026-12-09: 164 of 167 Rally attacks triggered before any damage).
        yield self._fire_own_steps(V.RALLY, attacker, side, enemy, event=target)
        yield self._fire_friends_steps(V.FRIEND_ATTACKS, side, enemy, event=attacker, skip=attacker)
        yield self._fire_own_steps(V.WHEN_ATTACKED, target, enemy, side, event=attacker)
        yield self._fire_friends_steps(V.FRIEND_ATTACKED, enemy, side, event=target)  # e.g. a secret
        killed = overkill = False
        # The "whenever" effects above may have killed either minion already.
        if attacker.alive and target.alive:
            self._clash(attacker, target, enemy)
            killed = not target.alive
            overkill = target.health < 0
            excess = max(-target.health, 0)
            yield self._drain_steps()
        yield self._resolve_deaths_steps(side, enemy)
        # _fire_own skips these if the attacker died in the clash.
        if killed:
            yield self._fire_own_steps(V.KILLS, attacker, side, enemy, event=target, amount=excess)
            if attacker.alive and attacker in side.fighters:
                yield self._fire_friends_steps(V.FRIEND_KILLS, side, enemy, event=attacker)
        if attacker.killed_by is target and not attacker.alive:
            yield self._fire_own_steps(V.KILLS_ATTACKER, target, enemy, side, event=attacker)
        if overkill:
            yield self._fire_own_steps(V.OVERKILL, attacker, side, enemy, event=target)
        yield self._fire_own_steps(V.AFTER_ATTACK, attacker, side, enemy, event=target)
        yield self._fire_friends_steps(V.FRIEND_AFTER_ATTACK, side, enemy, event=attacker)
        yield self._resolve_deaths_steps(side, enemy)

    def _clash(self, attacker, target, enemy):
        victims = [target]
        if V.CLEAVE in attacker.keywords:
            spot = enemy.fighters.index(target)
            victims += [enemy.fighters[i] for i in (spot - 1, spot + 1)
                        if 0 <= i < len(enemy.fighters)]
        strike_back = target.attack  # both hits use the stats from before the clash
        for victim in victims:
            self.deal(attacker, victim, attacker.attack)
        self._striker = attacker  # resilient does not soften the attacker's own hit back
        try:
            self.deal(target, attacker, strike_back)
        finally:
            self._striker = None

    def _resolve_deaths_steps(self, first, second):
        """Remove dead fighters one at a time (first side, left to right). For
        each: its deathrattles, then reborn, then friends' 'friend dies' and
        avenge effects, all before the next death is handled."""
        while True:
            found = next(((side, f) for side in (first, second)
                          for f in side.fighters if not f.alive), None)
            if found is None:
                # Board settled: "once you have space" effects get their chance.
                # What they do may cause deaths, so look again if any ran.
                if not (yield self._check_space_steps(first, second)):
                    return
                continue
            side, dead = found
            enemy = self.other(side)
            moment = Moment(dead, side, enemy, side.remove(dead))
            dead.left_at = (side, moment.position)
            side.dead.append(dead)
            refresh_auras(side)  # "for each friendly minion that died" counts it now
            self.note(f"   {side.label}: {dead.name} dies")
            set_off = False
            for index, (effect, values) in enumerate(dead.effects):
                if effect["trigger"] == V.DEATHRATTLE and self._may_run(dead, index, effect, None):
                    moment.values = values
                    set_off = True
                    for _ in range(self.deathrattle_runs(side)):
                        yield self._run_effect_steps(effect, moment)
            if set_off:
                for _ in range(self.deathrattle_runs(side)):
                    yield self._fire_friends_steps(V.FRIEND_DEATHRATTLE, side, enemy, event=dead)
            if V.REBORN in dead.keywords:
                again = make_fighter(dead.own_card, health=1)
                again.keywords.discard(V.REBORN)
                again.fresh = True  # comes back as the card: this game's bonuses apply
                yield self.summon_into_steps(side, enemy, moment.position, [again])
            yield self._fire_friends_steps(V.FRIEND_DIES, side, enemy, event=dead)
            yield self._count_avenge_steps(side, enemy, dead, moment.position)
            # "After any minion dies": that side's minions, then the other side's.
            for watcher_side, other in ((side, enemy), (enemy, side)):
                for watcher in list(watcher_side.fighters):
                    yield self._fire_own_steps(V.ANY_DIES, watcher, watcher_side, other, event=dead)
            yield self._drain_steps()
            # This death is handled: whatever now stands at the next attacker's
            # spot (a newcomer or the minion that slid left) holds that turn.
            if side.pointer_emptied:
                side.pointer_on_minion = side.next_idx < len(side.fighters)
                side.pointer_emptied = False

    def _count_avenge_steps(self, side, enemy, dead, spot):
        """Count one friendly death for every avenge effect on this side
        (living minions, then player cards); run those that reach X.
        spot: where the dead minion stood; a player card's avenge summons there
        (the hidden rule's awakened minion appears where the last death was)."""
        for owner in [*side.fighters, *side.players]:
            for index, (effect, values) in enumerate(owner.effects):
                on_board = owner in side.fighters
                if effect["trigger"] != V.AVENGE or not owner.alive or \
                        (isinstance(owner, Fighter) and not on_board) or \
                        not _type_matches(effect, dead) or \
                        (effect.get(V.EXCEPT_SUMMONED) and dead.name == effect.get("minion")) or \
                        (effect.get(V.ONLY_ONE) and any(f.name == effect.get("minion") for f in side.fighters)):
                    continue  # "only one": while it is on the board, deaths are not counted
                needed = _avenge_needed(effect, values)
                seen = owner.avenge_seen.get(index, 0) + 1
                owner.avenge_seen[index] = 0 if seen >= needed else seen
                if seen >= needed and self._may_run(owner, index, effect, dead):
                    position = side.fighters.index(owner) + 1 if on_board else min(spot, len(side.fighters))
                    yield self._run_effect_steps(effect, Moment(owner, side, enemy, position, dead, values))

    def _check_space_steps(self, first, second):
        """Fire 'once you have space' for each side with room on its board.
        Returns True if any effect ran."""
        ran = self.effect_runs
        for side in (first, second):
            # Destroyed minions waiting to come back go first, in the order destroyed.
            empty = not side.fighters  # one moment for all: the copies come back together
            for entry in [e for e in self.returning if e[0] is side]:
                if len(side.fighters) >= V.BOARD_SIZE:
                    break
                if entry[3] and not empty:
                    continue  # "after your last minion dies": not while one is left
                self.returning.remove(entry)
                yield self.summon_into_steps(side, self.other(side), min(entry[2], len(side.fighters)), [entry[1]])
            if len(side.fighters) < V.BOARD_SIZE and not self._hold_space:
                enemy = self.other(side)
                for player in side.players:
                    yield self._fire_player_steps(V.HAS_SPACE, player, side, enemy)
                for fighter in list(side.fighters):
                    yield self._fire_own_steps(V.HAS_SPACE, fighter, side, enemy)
        return self.effect_runs != ran

    # --- Firing effects -----------------------------------------------------
    @staticmethod
    def _may_run(owner, index, effect, event):
        """Per-combat checks: the event minion's type, and how many times this
        effect may still run this combat. Counts the run when it is allowed."""
        if not _type_matches(effect, event):
            return False
        wanted = effect.get(V.EVENT_TRIGGER)
        if wanted and (event is None or all(e["trigger"] != wanted for e, _ in event.effects)):
            return False
        limit = effect.get("limit") or (1 if effect["trigger"] in V.ONCE_PER_COMBAT_TRIGGERS else None)
        if limit is not None:
            used = owner.runs.get(index, 0)
            if used >= limit:
                return False
            owner.runs[index] = used + 1
        return True

    def _fire_own_steps(self, trigger, owner, side, enemy, event=None, amount=0, gain=(0, 0), when=None):
        """Run owner's effects with this trigger, while it is alive on the board.
        gain: (attack, health) just gained; when: a test each effect must pass.
        None when it has no effect with this trigger (most calls: no step is made)."""
        for effect, _ in owner.effects:
            if effect["trigger"] == trigger:
                return self._fire_own_run(trigger, owner, side, enemy, event, amount, gain, when)
        return None

    def _fire_own_run(self, trigger, owner, side, enemy, event, amount, gain, when):
        for index, (effect, values) in enumerate(owner.effects):
            if effect["trigger"] != trigger or (when is not None and not when(effect)):
                continue
            if not owner.alive or owner not in side.fighters:
                return
            if not self._may_run(owner, index, effect, event):
                continue
            position = side.fighters.index(owner) + 1
            yield self._run_or_owe_steps(owner, index, effect,
                             Moment(owner, side, enemy, position, event, values, amount, gain))

    def _fire_friends_steps(self, trigger, side, enemy, event=None, skip=None, amount=0, when=None):
        """A 'friendly minion ...' event: tell the side's minions, then its player cards.
        when: a test each effect must pass."""
        for friend in list(side.fighters):
            if friend is not skip:
                yield self._fire_own_steps(trigger, friend, side, enemy, event, amount, when=when)
        for player in side.players:
            yield self._fire_player_steps(trigger, player, side, enemy, event, amount, when=when)

    def _fire_player_steps(self, trigger, player, side, enemy, event=None, amount=0, when=None):
        """Run a player card's effects with this trigger. Its summons go to
        the right end of the board. None when it has none (no step is made)."""
        for effect, _ in player.effects:
            if effect["trigger"] == trigger:
                return self._fire_player_run(trigger, player, side, enemy, event, amount, when)
        return None

    def _fire_player_run(self, trigger, player, side, enemy, event, amount, when):
        for index, (effect, values) in enumerate(player.effects):
            if effect["trigger"] == trigger and (when is None or when(effect)) \
                    and self._may_run(player, index, effect, event):
                yield self._run_or_owe_steps(player, index, effect,
                                 Moment(player, side, enemy, len(side.fighters), event, values, amount))

    def _run_or_owe_steps(self, owner, index, effect, moment):
        """Run the effect. A "once you have space" summon that did not all fit
        owes the rest: it may run again at the next space, for those only
        (log: a 2-minion summon with room for 1 placed the 2nd later, 1 of 1)."""
        if effect["trigger"] != V.HAS_SPACE or "count" not in effect:
            yield self._run_effect_steps(effect, moment)
            return
        owed = owner.waiting.pop(index, effect["count"])
        start = moment.position
        yield self._run_effect_steps({**effect, "count": owed}, moment)
        left = owed - (moment.position - start)
        if left > 0 and len(moment.side.fighters) >= V.BOARD_SIZE:  # stopped by room, not by running out
            owner.waiting[index] = left
            owner.runs[index] -= 1  # not used up yet

    def _run_effect_steps(self, effect, moment):
        """Run one effect (its 'times' repeats too). Summons move moment.position
        along so repeated summons line up left to right."""
        repeats = effect.get("times", 1)
        if effect.get(V.PER_TYPE):
            repeats *= len({kind for f in moment.side.fighters if f.alive for kind in f.template.types})
        if not self._chain_depth:
            self._chain_summons = 0
        self._chain_depth += 1
        try:
            for _ in range(repeats):
                self.effect_runs += 1
                if self.effect_runs > V.MAX_EFFECT_RUNS:
                    raise Stalled
                if self.keep_log:
                    self.note(f"   {moment.side.label}: {moment.owner.name} - {describe_effect(effect)}")
                moment.position += (yield run_action_steps(self, effect, moment))
        finally:
            self._chain_depth -= 1
        yield self._drain_steps()

    def _drain_steps(self):
        """Fire waiting damage and shield events. Effects they run may add more;
        the outermost call keeps going until none are left."""
        if self._draining:
            return
        self._draining = True
        try:
            while self._pending:
                trigger, victim, side, source, amount = self._pending.pop(0)
                if side is None:
                    continue
                enemy = self.other(side)
                if trigger == V.WHEN_DAMAGED:
                    yield self._fire_own_steps(V.WHEN_DAMAGED, victim, side, enemy, event=source)
                elif trigger == V.FRIEND_DEALS_DAMAGE:  # here "victim" is the minion that dealt it
                    yield self._fire_friends_steps(V.FRIEND_DEALS_DAMAGE, side, enemy, event=victim, skip=victim, amount=amount)
                else:
                    yield self._fire_friends_steps(V.FRIEND_LOSES_SHIELD, side, enemy, event=victim)
                    # Its own shield counts too (log: the gain equalled the blocked hit, 4 of 4).
                    yield self._fire_friends_steps(V.SHIELD_BLOCKS, side, enemy, event=victim, amount=amount)
        finally:
            self._draining = False

    # --- Outcome ------------------------------------------------------------
    def _result(self):
        a, b = self.sides
        if a.fighters and b.fighters or not a.fighters and not b.fighters:
            return Result(None, 0, self.log)
        winner = a if a.fighters else b
        # Damage to the losing hero: winner's tier plus the tier of each survivor.
        damage = winner.tier + sum(f.template.tier for f in winner.fighters)
        return Result(winner.label, damage if self.damage_cap is None else min(damage, self.damage_cap), self.log)


# The same steps run to their end, for callers outside a chain (tests, scripts, set-up). Inside a chain
# the engine yields the *_steps versions instead (steps.py), so a deep chain never deepens Python's own
# call stack.
for _name in CHAIN_STEPS:
    setattr(Battle, _name, plain(f"{_name}_steps"))
del _name
