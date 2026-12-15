"""What effects do: choosing who they hit and carrying out each action.

Every function here gets the running Battle and a Moment (whose effect it
is and what set it off). The battle flow itself lives in combat.py.
"""

from dataclasses import dataclass, field, replace

from . import vocabulary as V
from .custom import EffectContext
from .models import DataError
from .steps import drive, stepped


class Stalled(Exception):
    """Effects kept setting each other off past the safety limit."""


@dataclass
class Moment:
    owner: object         # the Fighter (or combat.PlayerOwner) whose effect this is
    side: object          # the owner's Side
    enemy: object         # the other Side
    position: int         # where summons appear on the owner's side
    event_minion: object = None  # the minion that set it off, if any
    values: list | None = None   # counters of the card the effect comes from (None: the owner's)
    amount: int = 0              # a number the event carries (V.EVENT_AMOUNT)
    gain: tuple = (0, 0)         # (attack, health) the owner just gained (V.GAIN_STATS)
    kept: dict = field(default_factory=dict)  # id(effect) -> a pick that repeat runs of this moment reuse


def number(effect, field, moment):
    """An effect's number, plus the owner's counter if the effect adds one.
    A counter the owner does not have counts as 0."""
    counter = effect.get("counters", {}).get(field)
    values = (moment.owner.values if moment.values is None else moment.values) or []
    extra = values[counter - 1] if counter and counter <= len(values) else 0
    # logged_amount: counters read from the log are the game's own amount and replace the number.
    base = 0 if counter and effect.get(V.LOGGED_AMOUNT) and any(values) else effect.get(field, 0)
    stat = effect.get("plus_stat", {}).get(field)
    if stat in V.HAND_TOTALS:
        extra += sum(max(getattr(f, V.HAND_TOTALS[stat]), 0) for f in moment.side.hand)
    elif stat in V.HAND_HIGHEST:
        extra += max([max(getattr(f, V.HAND_HIGHEST[stat]), 0) for f in moment.side.hand], default=0)
    elif stat in V.EVENT_STATS:
        event = moment.event_minion
        extra += max(getattr(event, V.EVENT_STATS[stat]), 0) if event is not None else 0
    elif stat == V.EVENT_AMOUNT:
        extra += max(moment.amount, 0)
    elif stat in V.TARGET_STATS:
        pass  # added per target by the action (buff)
    elif stat in V.GAIN_STATS:
        extra += max(moment.gain[V.GAIN_STATS[stat]], 0)
    elif stat in V.DEITY_STATS:
        extra += deity_stat(moment.side, V.DEITY_STATS[stat])
    elif stat in V.OWN_STAT_TWICE:
        extra += 2 * max(getattr(moment.owner, V.OWN_STAT_TWICE[stat], 0), 0)
    elif stat == V.LEFT_ATTACK:
        left = _beside(moment)[0]
        extra += max(left.attack, 0) if left is not None else 0
    elif stat:  # a player card has no stats: 0. A dead owner keeps its last stats.
        extra += max(getattr(moment.owner, V.OWN_STAT_FIELDS[stat], 0), 0)
    return base + extra


def in_group(template, group):
    """True if a minion counts as `group`: every minion does, or one of its types, or its name
    (a golden copy counts as the plain card)."""
    return (group == V.EVERY_MINION or group in template.types
            or template.name in (group, group + V.GOLDEN_SUFFIX))


def _living(fighters, kind=None):
    return [f for f in fighters if f.alive and (not kind or kind in f.template.types)]


def _beside(moment):
    """(left, right) neighbours of the owner on its side; None where there is none."""
    fighters = moment.side.fighters
    if moment.owner in fighters:
        spot = fighters.index(moment.owner)
        spots = (spot - 1, spot + 1)
    else:  # owner already gone (deathrattle): its neighbours now touch at position
        spots = (moment.position - 1, moment.position)
    return tuple(fighters[i] if 0 <= i < len(fighters) else None for i in spots)


def _neighbours(moment):
    return [f for f in _beside(moment) if f is not None]


def _deathrattle_neighbours(moment, friends):
    """Living neighbours with a deathrattle that are not copies of the owner's own card."""
    own = _base_name(moment.owner.name)
    return [f for f in _neighbours(moment) if f in friends and has_deathrattle(f) and _base_name(f.name) != own]


def _kept_pick(battle, effect, moment, pool):
    """One random minion of pool, picked once per moment: repeat runs of the same trigger
    (extra deathrattles) reuse it while it is still on the board."""
    kept = moment.kept.get(id(effect))
    if kept is None:
        kept = moment.kept[id(effect)] = [battle.choose(pool)] if pool else []
    return [f for f in kept if f in moment.side.fighters and f.alive]


def _event_neighbours(moment):
    """Living minions next to the event minion, on whichever side it stands.
    None if it is no longer on the board."""
    event = moment.event_minion
    for fighters in (moment.side.fighters, moment.enemy.fighters):
        if event in fighters:
            spot = fighters.index(event)
            return _living([fighters[i] for i in (spot - 1, spot + 1) if 0 <= i < len(fighters)])
    return []


def _where_event_was(moment):
    """Living minions next to the event minion, or next to the spot it was
    removed from (a minion killed by an attack is gone before 'after this kills')."""
    near = _event_neighbours(moment)
    event = moment.event_minion
    if near or event is None or event.left_at is None:
        return near
    side, spot = event.left_at
    return _living([side.fighters[i] for i in (spot - 1, spot) if 0 <= i < len(side.fighters)])


def _one_of_each_type(friends, battle):
    """For each minion type on the board, a random friendly minion of it not
    already chosen. Types with the fewest minions choose first, so a minion of
    several types does not use up a type's only candidate."""
    chosen = []
    kinds = list(dict.fromkeys(k for f in friends for k in f.template.types))
    kinds.sort(key=lambda kind: sum(kind in f.template.types for f in friends))  # stable: ties keep board order
    for kind in kinds:
        pool = [f for f in friends if kind in f.template.types and f not in chosen]
        if pool:
            chosen.append(battle.choose(pool))
    return chosen


def _pick_one(pool, key, most):
    """The minion with the most (or least) of key; ties go to the leftmost,
    so the choice never needs a random number."""
    if not pool:
        return []
    return [(max if most else min)(pool, key=key)]


def has_deathrattle(fighter):
    """True if any of its effects (own or attached) is a deathrattle."""
    return any(e["trigger"] == V.DEATHRATTLE for e, _ in fighter.effects)


def has_battlecry(fighter):
    """True if any of its effects (own or attached) is a battlecry. Only battlecries the
    catalog knows count: one that does nothing in a fight has no effect to find."""
    return any(e["trigger"] == V.BATTLECRY for e, _ in fighter.effects)


def pick_targets(battle, effect, moment):
    """The fighters an effect hits. Only the chosen rule draws a random number,
    so adding rules never changes the results of existing seeds."""
    kind, owner = effect.get("type"), moment.owner
    friends = _living(moment.side.fighters, kind)
    if effect.get(V.WITH_KEYWORD):
        friends = [f for f in friends if effect[V.WITH_KEYWORD] in f.keywords]
    if effect.get(V.TIER_PARITY):
        friends = [f for f in friends if f.template.tier % 2 == (V.PARITIES.index(effect[V.TIER_PARITY]) + 1) % 2]
    others = [f for f in friends if f is not owner]
    foes = _living(moment.enemy.fighters)
    event = moment.event_minion

    def one(pool):
        return [battle.choose(pool)] if pool else []

    rules = {
        V.WOKEN_MINION: lambda: [f for f in friends if f.name in {e["minion"] for _, e in wakers(moment.side)}],
        V.PREVIOUS_TARGETS: lambda: _living(battle.last_targets.get(id(owner), [])),
        V.SELF: lambda: [owner] if owner in friends else [],
        V.ALL_FRIENDS: lambda: friends,
        V.OTHER_FRIENDS: lambda: others,
        V.RANDOM_FRIEND: lambda: one(friends),
        V.RANDOM_OTHER_FRIEND: lambda: one(others),
        V.ADJACENT_FRIENDS: lambda: [f for f in _neighbours(moment) if f in friends],
        V.LEFTMOST_FRIEND: lambda: friends[:1],
        V.LEFTMOST_FRIENDS: lambda: friends[:V.LEFTMOST_COUNT],
        V.RIGHTMOST_FRIEND: lambda: friends[-1:],
        V.LEFTMOST_IN_HAND: lambda: [f for f in moment.side.hand if not kind or kind in f.template.types][:1],
        V.EVENT_MINION: lambda: _living([event] if event is not None else [], kind),
        V.FRIEND_TO_LEFT: lambda: [f for f in _beside(moment)[:1] if f in friends],
        V.FRIEND_TO_RIGHT: lambda: [f for f in _beside(moment)[1:] if f in friends],
        # One minion alone is both leftmost and rightmost: it is picked once.
        V.LEFT_AND_RIGHTMOST_FRIENDS: lambda: list(dict.fromkeys(friends[:1] + friends[-1:])),
        V.HIGHEST_ATTACK_FRIEND: lambda: _pick_one(friends, lambda f: f.attack, most=True),
        V.HIGHEST_HEALTH_FRIEND: lambda: _pick_one(friends, lambda f: f.health, most=True),
        V.LOWEST_ATTACK_FRIEND: lambda: _pick_one(friends, lambda f: f.attack, most=False),
        V.LOWEST_HEALTH_FRIEND: lambda: _pick_one(friends, lambda f: f.health, most=False),
        V.HIGHEST_HEALTH_ENEMY: lambda: _pick_one(foes, lambda f: f.health, most=True),
        V.LOWEST_HEALTH_ENEMY: lambda: _pick_one(foes, lambda f: f.health, most=False),
        V.EVENT_NEIGHBOURS: lambda: _event_neighbours(moment),
        V.RANDOM_EVENT_NEIGHBOUR: lambda: one(_where_event_was(moment)),
        V.KILLER: lambda: _living([owner.killed_by]) if getattr(owner, "killed_by", None) is not None
                          and owner.killed_by in moment.side.fighters + moment.enemy.fighters else [],
        V.ONE_OF_EACH_TYPE: lambda: _one_of_each_type(friends, battle),
        V.LEFTMOST_DEATHRATTLE_FRIEND: lambda: [f for f in others if has_deathrattle(f)][:1],
        V.RIGHTMOST_DEATHRATTLE_FRIEND: lambda: [f for f in others if has_deathrattle(f)][-1:],
        V.RIGHTMOST_BATTLECRY_FRIEND: lambda: [f for f in others if has_battlecry(f)][-1:],
        V.RANDOM_ADJACENT_DEATHRATTLE_FRIEND: lambda: _kept_pick(battle, effect, moment,
                                                                 _deathrattle_neighbours(moment, friends)),
        V.ADJACENT_DEATHRATTLE_FRIENDS: lambda: _deathrattle_neighbours(moment, friends),
        V.EVENT_AND_NEIGHBOURS: lambda: (_living([event]) if event is not None else []) + _event_neighbours(moment),
        V.ALL_ENEMIES: lambda: foes,
        V.RANDOM_ENEMY: lambda: one(foes),
        V.LEFTMOST_ENEMY: lambda: foes[:1],
        V.RIGHTMOST_ENEMY: lambda: foes[-1:],
        V.STRONGEST_ENEMY: lambda: _pick_one(foes, lambda f: f.attack, most=True),
        V.ALL_OTHER_MINIONS: lambda: [f for f in _living(moment.side.fighters + moment.enemy.fighters)
                                      if f is not owner],
    }
    picked = rules[effect["target"]]()
    battle.last_targets[id(owner)] = picked
    return picked


# --- Actions: each returns how many minions it added at moment.position ------
def summon_steps(battle, effect, moment):
    if effect.get(V.ONLY_ONE) and any(f.name == effect["minion"] for f in moment.side.fighters):
        return 0
    discard = effect.get(V.DISCARD_HAND, 0)
    if discard:  # "discard your N right-most cards to summon": needs N cards in the hand
        if len(moment.side.hand) < discard:
            return 0
        del moment.side.hand[-discard:]
    template = battle.template(effect["minion"])
    newcomers = [battle.new_fighter(template) for _ in range(effect["count"])]
    for stat in ("attack", "health"):
        if any(stat in part for part in (effect, effect.get("counters", {}), effect.get("plus_stat", {}))):
            for newcomer in newcomers:
                setattr(newcomer, stat, number(effect, stat, moment))
    for newcomer in newcomers:
        newcomer.health = max(newcomer.health, 1)
        newcomer.fresh = True  # made from its card: gets this game's bonuses when placed
    if effect.get(V.KEEP_KEYWORDS):
        passed = moment.owner.keywords & set(V.BONUS_KEYWORDS)
        for newcomer in newcomers:
            newcomer.keywords |= passed
    placed = yield battle.summon_into_steps(moment.side, moment.enemy, moment.position, newcomers)
    battle.last_targets[id(moment.owner)] = newcomers[:placed]  # "give them ..." next
    for _ in [] if battle.last_cut else newcomers[placed:]:  # "any that don't fit ..." (not when cut)
        if V.OVERFLOW in effect:
            yield battle._run_effect_steps(effect[V.OVERFLOW], moment)
    if effect.get(V.ATTACKS_NOW):
        for newcomer in newcomers[:placed]:
            yield battle.attack_now_steps(newcomer, moment.side, moment.enemy)
    return placed


def attack_now_steps(battle, effect, moment):
    """Each target makes one extra attack now, left to right."""
    for fighter in pick_targets(battle, effect, moment):
        yield battle.attack_now_steps(fighter, moment.side, moment.enemy)
    return 0


def summon_copy_steps(battle, effect, moment):
    """An exact copy of each target (stats, keywords, counters, attached
    effects) just right of it (log: 4 of 4). attack/health: the copy's stats."""
    # "Previous targets" may be dead by now (destroyed by this card earlier):
    # their copy goes where this effect summons, as they were when picked.
    if effect["target"] == V.PREVIOUS_TARGETS:
        originals = list(battle.last_targets.get(id(moment.owner), []))
    else:
        originals = pick_targets(battle, effect, moment)
    for original in originals:
        copy = battle.copy_fighter(original)
        for stat in ("attack", "health"):
            if stat in effect:
                setattr(copy, stat, effect[stat])
        if original in moment.side.fighters:
            yield battle.summon_into_steps(moment.side, moment.enemy, moment.side.fighters.index(original) + 1, [copy])
        elif not original.alive:
            moment.position += (yield battle.summon_into_steps(moment.side, moment.enemy, moment.position, [copy]))
    return 0  # placed beside their originals, not at the effect's position


def grow_counter(battle, effect, moment):
    """The owner's counter grows ("improve this by +1/+1": later effects that
    add this counter give more). Kept for the rest of the combat. An attached
    card grows its own counters (the ones its effects read), not the host's."""
    values = moment.owner.values if moment.values is None else moment.values
    spot = effect["counter"] - 1
    values += [0] * (spot + 1 - len(values))
    values[spot] += effect["amount"]
    return 0


def wakers(side):
    """(player card, its effect) for each player card on this side that wakes
    a minion with stats from its counters (see V.WOKEN_MINION)."""
    return [(p, e) for p in side.players for e, _ in p.effects
            if e["action"] == V.SUMMON and e["trigger"] == V.AVENGE and e.get("counters")]


def deity_stat(side, stat):
    """The "attack" or "health" the hidden rule's Deity wakes with (the rule's
    counters); 0 if the side has no such rule."""
    for player, waking in wakers(side):
        counter = waking["counters"].get(stat)
        if counter and counter <= len(player.values):
            return max(player.values[counter - 1], 0)
    return 0


def stats_gained_steps(battle, effect, moment, fighter, attack, health):
    """Tell the side a friendly minion gained stats (see Battle.stats_gained)."""
    if (attack > 0 or health > 0) and fighter.alive and fighter in moment.side.fighters:
        yield battle.stats_gained_steps(moment.side, fighter, attack, health, effect["trigger"])


def _target_stat(fighter, stat):
    """A target's own stat for "double its attack" / "half its attack" (rounded down)."""
    value = max(getattr(fighter, V.TARGET_STATS[stat]), 0)
    return value // 2 if stat in V.TARGET_HALVED else value


def buff_steps(battle, effect, moment):
    attack, health = number(effect, "attack", moment), number(effect, "health", moment)
    if effect.get(V.TAVERN_SPELL):  # the player's tavern spell bonus this game
        attack, health = attack + moment.side.spell_attack, health + moment.side.spell_health
    own = effect.get("plus_stat", {})
    for fighter in pick_targets(battle, effect, moment):
        # "Double its attack": each target adds its own stat (read before the change).
        mine = {field: _target_stat(fighter, own[field]) if own.get(field) in V.TARGET_STATS else 0
                for field in ("attack", "health")}
        fighter.attack += attack + mine["attack"]
        fighter.health += health + mine["health"]
        yield stats_gained_steps(battle, effect, moment, fighter, attack + mine["attack"], health + mine["health"])
    if effect["target"] == V.WOKEN_MINION:  # the stored stats grow too (a later waking keeps them)
        for player, waking in wakers(moment.side):
            for stat, amount in (("attack", attack), ("health", health)):
                counter = waking["counters"].get(stat)
                if counter:
                    player.values += [0] * (counter - len(player.values))
                    player.values[counter - 1] += amount
    return 0


def destroy(battle, effect, moment):
    """Mark targets to die (like poison). With return_copy, an exact copy of
    each comes back where it stood once its side has space; with
    return_after_last, once its side has no minion left."""
    for fighter in pick_targets(battle, effect, moment):
        after_last = bool(effect.get(V.RETURN_AFTER_LAST))
        if effect.get(V.RETURN_COPY) or after_last:
            side = next(s for s in battle.sides if fighter in s.fighters)
            copy = battle.copy_fighter(fighter)  # without its auras: the board gives them again
            battle.returning.append((side, copy, side.fighters.index(fighter), after_last))
        fighter.doomed = True
    return 0


def summon_dead_steps(battle, effect, moment):
    """Copies of the first friendly minions (of a type) that died this combat,
    with the highest attack and health each had. A player card's woken
    minion does not count."""
    woken = {e["minion"] for _, e in wakers(moment.side)}
    kind = effect.get("type")
    pool = [d for d in moment.side.dead
            if d.name not in woken and (not kind or kind in d.template.types)][:effect["count"]]
    if effect.get(V.PLAIN):
        newcomers = [battle.new_fighter(d.own_card) for d in pool]
        for newcomer in newcomers:
            newcomer.fresh = True  # made from its card: gets this game's bonuses when placed
    else:
        newcomers = [battle.new_fighter(d.own_card, d.peak_attack, d.peak_health) for d in pool]
    return (yield battle.summon_into_steps(moment.side, moment.enemy, moment.position, newcomers))


def pool_minions(battle, effect, side):
    """Library minions a random summon may pick: in the shop pool, not golden,
    of the type / with a deathrattle / of the side's tier if asked.
    Sorted by name so a seed always gives the same picks."""
    kind = effect.get("type")
    return sorted((m for m in battle.minions.values()
                   if m.pool and not m.name.endswith(V.GOLDEN_SUFFIX)
                   and (not kind or kind in m.types)
                   and (not effect.get(V.WITH_DEATHRATTLE) or any(e["trigger"] == V.DEATHRATTLE for e in m.effects))
                   and (not effect.get(V.OWN_TIER) or m.tier == side.tier)), key=lambda m: m.name)


def summon_random_steps(battle, effect, moment):
    """Random minions from the pool (each picked on its own: repeats allowed).
    Nothing happens if no library minion fits."""
    pool = pool_minions(battle, effect, moment.side)
    if not pool:
        return 0
    newcomers = [battle.new_fighter(battle.choose(pool)) for _ in range(effect["count"])]
    for newcomer in newcomers:
        newcomer.fresh = True  # made from its card: gets this game's bonuses when placed
    return (yield battle.summon_into_steps(moment.side, moment.enemy, moment.position, newcomers))


def _card_gotten_steps(battle, effect, moment):
    """One card came to the hand: tell the side, unless "a card is added to your hand" itself got it (no loops)."""
    if effect["trigger"] != V.CARD_TO_HAND:
        yield battle.card_gotten_steps(moment.side)


def get_cards_steps(battle, effect, moment):
    """Cards that are no minions, or whose minion never matters in this fight. Not kept in the hand: how many
    cards it already holds isn't known (the log's hand is read for minions only), so a full one stops nothing."""
    for _ in range(effect["count"]):
        yield _card_gotten_steps(battle, effect, moment)
    return 0


def get_random_steps(battle, effect, moment):
    """Random pool minions into the owner's hand (while it has room). The
    owner remembers them, for a later 'summon the ones this got'."""
    pool = pool_minions(battle, effect, moment.side)
    for _ in range(effect["count"]):
        if not pool or len(moment.side.hand) >= V.HAND_SIZE:
            break
        fighter = battle.new_fighter(battle.choose(pool))
        fighter.fresh = True
        moment.side.hand.append(fighter)
        battle.gotten.setdefault(id(moment.owner), []).append(fighter)
        yield _card_gotten_steps(battle, effect, moment)
    return 0


def summon_from_hand_steps(battle, effect, moment):
    """Copies of minions in the hand (of a type): the highest-attack ones or
    random ones. +attack/+health first go on the hand minion itself, so the
    copy and the hand keep them. The hand is not changed otherwise."""
    kind = effect.get("type")
    # A hand minion already summoned this combat is not summoned again (log:
    # a second "summon the highest-attack" took the next one, 1 of 1).
    pool = [f for f in moment.side.hand if (not kind or kind in f.template.types)
            and id(f) not in battle.summoned_from_hand]
    pick = effect["pick"]
    if pick == V.GOT_BY_THIS:
        got = battle.gotten.get(id(moment.owner), [])
        chosen = [f for f in pool if any(f is g for g in got)][:effect["count"]]
    elif pick == "random":
        chosen = battle.choose_many(pool, effect["count"])
    else:  # sorted() keeps hand order among equals: ties go to the leftmost
        stat = "health" if pick == "highest_health" else "attack"
        chosen = sorted(pool, key=lambda f: -getattr(f, stat))[:effect["count"]]
    for fighter in chosen:
        fighter.attack += effect.get("attack", 0)
        fighter.health += effect.get("health", 0)
    newcomers = [battle.copy_fighter(f) for f in chosen]
    placed = yield battle.summon_into_steps(moment.side, moment.enemy, moment.position, newcomers)
    battle.summoned_from_hand |= {id(f) for f in chosen[:placed]}
    battle.last_targets[id(moment.owner)] = newcomers[:placed]
    return placed


def give_keyword_steps(battle, effect, moment):
    for fighter in pick_targets(battle, effect, moment):
        keyword = effect["keyword"]
        if keyword == V.RANDOM_BONUS_KEYWORD:
            missing = [k for k in V.BONUS_KEYWORDS if k not in fighter.keywords]
            if not missing:
                continue  # it has them all already
            keyword = battle.choose(missing)
        gained = keyword not in fighter.keywords
        if not gained and keyword == V.DIVINE_SHIELD:
            fighter.shield_hits += effect.get(V.EXTRA_HITS, 0)
        fighter.keywords.add(keyword)
        if gained and keyword in V.BONUS_KEYWORDS:
            side = next((s for s in battle.sides if fighter in s.fighters), None)
            if side is not None:
                yield battle.keyword_gained_steps(side, fighter)
    return 0


def remove_keywords(battle, effect, moment):
    """The named keywords, or every bonus keyword. Resilient goes however often it halves."""
    gone = set(effect.get(V.KEYWORD_LIST, V.BONUS_KEYWORDS))
    if V.RESILIENT in gone:
        gone.add(V.RESILIENT_TWICE)
    for fighter in pick_targets(battle, effect, moment):
        fighter.keywords -= gone
    return 0


def damage(battle, effect, moment):
    for fighter in pick_targets(battle, effect, moment):
        battle.deal(None, fighter, number(effect, "amount", moment))
    return 0


def play_gem_steps(battle, effect, moment):
    """Each target gets the side's current gem stats. A gem played by a
    'whenever a gem is played on this' effect does not set that trigger off
    again, so two such minions cannot pass gems back and forth forever."""
    side = moment.side
    for fighter in pick_targets(battle, effect, moment):
        fighter.attack += side.gem_attack
        fighter.health += side.gem_health
        yield stats_gained_steps(battle, effect, moment, fighter, side.gem_attack, side.gem_health)
        yield battle.gem_played_steps(side, fighter, moment.owner, effect["trigger"])
    return 0


def gem_bonus(battle, effect, moment):
    moment.side.gem_attack += number(effect, "attack", moment)
    moment.side.gem_health += number(effect, "health", moment)
    return 0


def spell_bonus(battle, effect, moment):
    moment.side.spell_attack += number(effect, "attack", moment)
    moment.side.spell_health += number(effect, "health", moment)
    return 0


def custom(battle, effect, moment):
    name = effect["script"]
    script = battle.scripts.get(name)
    if script is None:
        raise DataError(f"Custom effect file {name!r} was not found. "
                        "Check data/effects/, then press 'Reload effect files'.")
    context = EffectContext(battle, moment)
    try:
        script.run(context)
    except (DataError, Stalled):
        raise
    except Exception as err:  # a mistake inside the effect file: name it
        raise DataError(f"Custom effect {name!r} failed: {err!r}") from err
    return context.placed


# Which function runs each action. A test checks this matches vocabulary.ACTIONS.
def game_buff_steps(battle, effect, moment):
    """+attack/+health this game for a type, a minion name or every minion: the ones on the
    board and in the hand now (unless pool_only), and every one summoned
    from its card later this combat (the side's total)."""
    attack, health = number(effect, "attack", moment), number(effect, "health", moment)
    group, side = effect["group"], moment.side
    if effect.get(V.TAVERN_SPELL):
        attack, health = attack + side.spell_attack, health + side.spell_health
    if not effect.get(V.POOL_ONLY):
        for fighter in side.fighters + side.hand:
            if fighter.alive and in_group(fighter.template, group):
                fighter.attack += attack
                fighter.health += health
                yield stats_gained_steps(battle, effect, moment, fighter, attack, health)
    total = side.game_bonus.setdefault(group, [0, 0])
    total[0] += attack
    total[1] += health
    return 0


def trigger_deathrattles_steps(battle, effect, moment):
    """Run each target's deathrattles where it stands; it stays on the board."""
    for fighter in pick_targets(battle, effect, moment):
        yield battle.run_deathrattles_steps(fighter, moment.side)
    return 0


def split_stats(battle, effect, moment):
    """Each point of the owner's attack, then of its health, goes to one
    random target (log: a 1/1 gave +1 attack and +1 health to two random
    friends). The owner keeps its stats."""
    targets = pick_targets(battle, effect, moment)
    if not targets:
        return 0
    for stat in ("attack", "health"):
        counts = battle.distribute(max(getattr(moment.owner, stat, 0), 0), targets)
        for target, extra in zip(targets, counts):
            setattr(target, stat, getattr(target, stat) + extra)
    return 0


def summon_combined_steps(battle, effect, moment):
    """Each: one random part's card with the attack, health, keywords and
    effects of it and one other random part added (log: 2 of 2 creations
    matched "card of one part, stats of two"). also_get: a copy to the hand."""
    parts = [battle.minions[name] for name in effect["parts"] if name in battle.minions]
    made = []
    for _ in range(effect["count"]):
        if len(parts) < 2:
            break
        body = battle.choose(parts)
        partner = battle.choose([p for p in parts if p is not body])
        # Its own card: a reborn creation comes back as the creation (log: 8/1, not the body's 6/1).
        card = replace(body, name=f"{body.name}{V.PART_JOIN}{partner.name}",
                       attack=body.attack + partner.attack, health=body.health + partner.health,
                       keywords=list(dict.fromkeys([*body.keywords, *partner.keywords])),
                       types=list(dict.fromkeys([*body.types, *partner.types])),
                       effects=[*body.effects, *partner.effects], pool=False)
        fighter = battle.new_fighter(card)
        fighter.fresh = True  # made from cards: gets this game's bonuses when placed
        made.append(fighter)
    for fighter in made:
        if effect.get(V.ALSO_GET) and len(moment.side.hand) < V.HAND_SIZE:
            moment.side.hand.append(battle.copy_fighter(fighter))
            yield _card_gotten_steps(battle, effect, moment)
    return (yield battle.summon_into_steps(moment.side, moment.enemy, moment.position, made))


def trigger_battlecries_steps(battle, effect, moment):
    """Run each target's battlecries where it stands."""
    for fighter in pick_targets(battle, effect, moment):
        yield battle.run_battlecries_steps(fighter, moment.side)
    return 0


def grant(battle, effect, moment):
    """Give each target the stored effect (no counters of its own)."""
    for fighter in pick_targets(battle, effect, moment):
        fighter.attached_effects.append((dict(effect["effect"]), []))
    return 0


def gain_deathrattles(battle, effect, moment):
    """The owner gains the deathrattles of the minion that set it off
    ("after a friendly deathrattle minion dies, gain its deathrattle")."""
    event, owner = moment.event_minion, moment.owner
    if event is None or not hasattr(owner, "attached_effects") or event is owner:
        return 0
    owner.attached_effects += [(e, list(v)) for e, v in event.effects if e["trigger"] == V.DEATHRATTLE]
    return 0


def set_health(battle, effect, moment):
    """Targets' health becomes the amount (their damage is forgotten: the
    amount is their new max health too)."""
    for fighter in pick_targets(battle, effect, moment):
        fighter.damage = 0
        fighter.health = effect["amount"]
    return 0


def _base_name(name):
    return name[:-len(V.GOLDEN_SUFFIX)] if name.endswith(V.GOLDEN_SUFFIX) else name


def copy_deathrattles(battle, effect, moment):
    """The owner gains the deathrattles of the first `count` friendly minions,
    left to right, that have one, skipping other copies of its own card
    ("except other ..."; from the card text, not yet seen in a log)."""
    owner = moment.owner
    if not hasattr(owner, "attached_effects"):
        return 0
    own = _base_name(owner.name)
    sources = [f for f in moment.side.fighters if f is not owner and f.alive
               and _base_name(f.name) != own
               and any(e["trigger"] == V.DEATHRATTLE for e, _ in f.effects)][:effect["count"]]
    for source in sources:
        owner.attached_effects += [(e, list(v)) for e, v in source.effects if e["trigger"] == V.DEATHRATTLE]
    return 0


def become_copy(battle, effect, moment):
    """The owner turns into an exact copy of the minion to its left, as that
    minion is now (stats, keywords, effects); it keeps its place and is not
    summoned. Its own start-of-combat effects do not run (log: 1 of 1): the
    start-of-combat pass goes over the board as it was."""
    owner, fighters = moment.owner, moment.side.fighters
    if owner not in fighters or fighters.index(owner) == 0:
        return 0
    spot = fighters.index(owner)
    copy = battle.copy_fighter(fighters[spot - 1])
    fighters[spot] = copy
    battle.last_targets[id(owner)] = [copy]
    return 0


def always_on(battle, effect, moment):
    """Always-on rules (V.ALWAYS_ACTIONS) never run as an action: the engine
    reads them where they apply (Battle.deathrattle_runs, auras.refresh_auras)."""
    return 0


# Plain versions (run to their end) of the runners that are steps (steps.py), for callers outside a chain.
summon = stepped(summon_steps)
attack_now = stepped(attack_now_steps)
summon_copy = stepped(summon_copy_steps)
stats_gained = stepped(stats_gained_steps)
buff = stepped(buff_steps)
summon_dead = stepped(summon_dead_steps)
summon_random = stepped(summon_random_steps)
get_random = stepped(get_random_steps)
get_cards = stepped(get_cards_steps)
summon_from_hand = stepped(summon_from_hand_steps)
give_keyword = stepped(give_keyword_steps)
play_gem = stepped(play_gem_steps)
game_buff = stepped(game_buff_steps)
trigger_deathrattles = stepped(trigger_deathrattles_steps)
summon_combined = stepped(summon_combined_steps)
trigger_battlecries = stepped(trigger_battlecries_steps)

ACTION_RUNNERS = {
    V.EXTRA_DEATHRATTLES: always_on,
    V.EXTRA_BATTLECRIES: always_on,
    V.ALL_TYPES: always_on,
    V.COPY_DEATHRATTLES: copy_deathrattles,
    V.BECOME_COPY: become_copy,
    V.AURA_ATTACK: always_on,
    V.AURA_PER_DEAD: always_on,
    V.AURA_PER_HERO_DAMAGE: always_on,
    V.AURA_HERO_LOW: always_on,
    V.SET_HEALTH: set_health,
    V.ATTACK_NOW: attack_now,
    V.GROW_COUNTER: grow_counter,
    V.SUMMON_COPY: summon_copy,
    V.TRIGGER_BATTLECRIES: trigger_battlecries,
    V.SPLIT_STATS: split_stats,
    V.SUMMON_COMBINED: summon_combined,
    V.GET_RANDOM: get_random,
    V.GET_CARDS: get_cards,
    V.TRIGGER_DEATHRATTLES: trigger_deathrattles,
    V.GRANT: grant,
    V.GAIN_DEATHRATTLES: gain_deathrattles,
    V.GAME_BUFF: game_buff,
    V.SUMMON: summon,
    V.BUFF: buff,
    V.GIVE_KEYWORD: give_keyword,
    V.DAMAGE: damage,
    V.CUSTOM: custom,
    V.PLAY_GEM: play_gem,
    V.GEM_BONUS: gem_bonus,
    V.SPELL_BONUS: spell_bonus,
    V.REMOVE_KEYWORDS: remove_keywords,
    V.DESTROY: destroy,
    V.SUMMON_DEAD: summon_dead,
    V.SUMMON_FROM_HAND: summon_from_hand,
    V.SUMMON_RANDOM: summon_random,
}


# What the engine runs inside a chain: the step version where there is one (it may set off more effects).
ACTION_STEPS = {**ACTION_RUNNERS, **{action: globals()[f"{runner.__name__}_steps"]
                                     for action, runner in ACTION_RUNNERS.items() if f"{runner.__name__}_steps" in globals()}}


def run_action(battle, effect, moment):
    return drive(run_action_steps(battle, effect, moment))


def run_action_steps(battle, effect, moment):
    """The action's step (or plain result): the engine yields it (steps.py)."""
    return ACTION_STEPS[effect["action"]](battle, effect, moment)
