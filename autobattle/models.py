"""Shapes of the saved data (minions, effects, warbands) and the checks on them."""

from dataclasses import dataclass, field, asdict

from . import vocabulary as V


class DataError(ValueError):
    """Something the user entered or a saved file holds is not usable."""


@dataclass
class Minion:
    """A minion as designed in the library (not a live copy in a battle)."""
    name: str
    tier: int
    attack: int
    health: int
    types: list = field(default_factory=list)
    keywords: list = field(default_factory=list)
    effects: list = field(default_factory=list)
    # In the shop pool: random "summon a random minion" effects may pick it.
    # Tokens and golden copies are not. Older files have no field: in the pool.
    pool: bool = True

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, raw):
        try:
            return cls(**raw)
        except TypeError as err:
            raise DataError(f"Saved minion has wrong fields: {err}") from err


@dataclass
class Slot:
    """One position on a warband's board. Attack/health/keywords replace the
    minion's own when set, because minions in a real game are usually buffed
    (an imported board sets all three from the game log)."""
    minion: str
    attack: int | None = None
    health: int | None = None
    keywords: list | None = None
    values: list | None = None  # its counters (V.COUNTERS), e.g. from the game log
    # Things attached to it in the game (imported, not simulated yet):
    # [{"card": game card id, "name", "count", "values": [counters]}], plus
    # "copies": a library minion whose deathrattles this attached card carries.
    attached: list | None = None


@dataclass
class Warband:
    """One player's board: tier plus minions in order, left to right.
    hand and extras come from board import. Hand minions never fight; their
    stats and "in your hand" effects are used in combat."""
    name: str
    tier: int = V.MIN_TIER
    slots: list = field(default_factory=list)
    hand: list = field(default_factory=list)    # Slots, left to right
    # Player-owned cards: [{"card": game card id, "name", "kind", "values"}]
    extras: list = field(default_factory=list)
    build: int | None = None  # game version it was imported from (None: made by hand)
    gems: list | None = None  # extra [attack, health] each gem gives this game (None: none)
    spell_bonus: list | None = None  # extra [attack, health] tavern spells give this game (None: none)
    hero_health: int | None = None  # hero's health left, armor not counted (None: unknown)
    hero_damage: int | None = None  # damage the hero has taken this game (None: unknown = 0)

    def every_slot(self):
        """Board then hand: every place a library minion is used."""
        return [*self.slots, *self.hand]

    def to_dict(self):
        raw = asdict(self)
        for key in ("build", "gems", "spell_bonus", "hero_health", "hero_damage"):
            if raw[key] is None:
                del raw[key]  # hand-made warbands keep their old file shape
        return raw

    @classmethod
    def from_dict(cls, raw):
        try:
            slots = [Slot(**slot) for slot in raw.get("slots", [])]
            hand = [Slot(**slot) for slot in raw.get("hand", [])]
            extras = [_old_kind_fixed(dict(e)) for e in raw.get("extras", [])]
            return cls(name=raw["name"], tier=raw["tier"], slots=slots, hand=hand, extras=extras,
                       build=raw.get("build"), gems=raw.get("gems"), spell_bonus=raw.get("spell_bonus"),
                       hero_health=raw.get("hero_health"), hero_damage=raw.get("hero_damage"))
        except (TypeError, KeyError) as err:
            raise DataError(f"Saved warband has wrong fields: {err}") from err


def _old_kind_fixed(entry):
    """Files saved before kinds had stored words used the screen label."""
    labels = {label: key for key, label in V.PLAYER_CARD_KINDS.items()}
    entry["kind"] = labels.get(entry.get("kind"), entry.get("kind"))
    return entry


@dataclass
class PlayerCard:
    """A card the player owns that is not a minion (hero power, trinket, ...),
    with the effects it has in combat."""
    name: str
    kind: str
    effects: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, raw):
        try:
            return cls(**raw)
        except TypeError as err:
            raise DataError(f"Saved player card has wrong fields: {err}") from err


def _check_int(label, value, low, high):
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise DataError(f"{label} must be a whole number from {low} to {high}, got {value!r}.")


def effect_parts(effects):
    """Every effect in a list, plus each effect a grant inside it gives
    (so summon names inside given effects are checked and renamed too)."""
    for effect in effects:
        yield effect
        if isinstance(effect.get("effect"), dict):
            yield from effect_parts([effect["effect"]])


def validate_effect(effect):
    """Raise DataError unless the effect is one the combat engine can run.
    Which fields each action takes: vocabulary.ACTION_FIELDS."""
    trigger, action = effect.get("trigger"), effect.get("action")
    if trigger not in V.TRIGGERS:
        raise DataError(f"Unknown effect trigger {trigger!r}.")
    if action not in V.ACTIONS:
        raise DataError(f"Unknown effect action {action!r}.")
    _check_fields(effect, action)
    _check_trigger_rules(effect, trigger, action)
    _check_counters(effect, action)
    if "target" in V.ACTION_FIELDS[action][0] and effect["target"] not in V.TARGETS[action]:
        raise DataError(f"Target {effect['target']!r} does not fit action {action!r}.")
    _VALUE_CHECKS.get(action, lambda e: None)(effect)


def _check_fields(effect, action):
    """Every field belongs to this action (or to every effect), every
    required one is there, and on/off fields are true."""
    required, optional = V.ACTION_FIELDS[action]
    allowed = V.COMMON_FIELDS | required | optional
    if action in V.COUNTER_FIELDS:
        allowed = allowed | {"counters", "plus_stat"}
    unknown = sorted(set(effect) - allowed)
    if unknown:
        raise DataError(f"Action {action!r} does not use {', '.join(map(repr, unknown))}.")
    missing = sorted(required - set(effect))
    if missing:
        raise DataError(f"Action {action!r} needs {', '.join(map(repr, missing))}.")
    if effect.get(V.RETURN_COPY) and effect.get(V.RETURN_AFTER_LAST):
        raise DataError("Choose one: copies come back once there is space, or after the last minion dies.")
    for switch in V.SWITCHES & set(effect):
        if effect[switch] is not True:
            raise DataError(f"{switch!r} must be true or left out, got {effect[switch]!r}.")


def _check_trigger_rules(effect, trigger, action):
    """Fields that depend on the trigger rather than the action."""
    if trigger == V.AVENGE:
        _check_int("Avenge count", effect.get("avenge"), 1, V.MAX_AVENGE)
    elif "avenge" in effect:
        raise DataError("Only an avenge effect has an avenge count.")
    if V.AVENGE_COUNTER in effect:
        if trigger != V.AVENGE:
            raise DataError("Only an avenge effect can take its count from a counter.")
        if effect[V.AVENGE_COUNTER] not in V.COUNTERS:
            raise DataError(f"Unknown counter {effect[V.AVENGE_COUNTER]!r}.")
    if trigger == V.REACHES_ATTACK:
        _check_int("At least (attack)", effect.get("at_least"), 1, V.MAX_STAT)
    elif "at_least" in effect:
        raise DataError("Only a 'once this reaches an Attack' effect has an 'at least' number.")
    if effect.get(V.FIRST) and trigger != V.START_OF_COMBAT:
        raise DataError("Only a Start of Combat effect can go first (before the minions' Start of Combat).")
    if effect.get(V.EACH_EXCESS) and trigger != V.EXCESS_SUMMON:
        raise DataError("Only a 'would summon a minion with no room' effect can fire for each extra minion.")
    if effect.get(V.EXCEPT_SUMMONED) and trigger != V.AVENGE:
        raise DataError("Only an avenge summon can leave its own summons out of the count.")
    if (trigger == V.ALWAYS) != (action in V.ALWAYS_ACTIONS):
        raise DataError("'While this is on the board' goes only with an always-on rule "
                        "(e.g. extra deathrattles), and the other way round.")
    if "times" in effect:
        _check_int("Times", effect["times"], 1, V.MAX_TIMES)
    if "limit" in effect:
        _check_int("Most times each combat", effect["limit"], 1, V.MAX_TIMES)
    if effect.get("event_type") and trigger not in V.EVENT_TYPE_TRIGGERS:
        raise DataError(f"Trigger {trigger!r} cannot be limited to one friendly minion type.")
    if effect.get(V.EVENT_TRIGGER) is not None:
        if trigger not in V.EVENT_TYPE_TRIGGERS:
            raise DataError(f"Trigger {trigger!r} cannot be limited to minions with a trigger.")
        if effect[V.EVENT_TRIGGER] not in V.TRIGGERS:
            raise DataError(f"Unknown trigger {effect[V.EVENT_TRIGGER]!r}.")


def _check_counters(effect, action):
    """Counters and own stats added to an effect's numbers."""
    for field_name, counter in effect.get("counters", {}).items():
        if field_name not in V.COUNTER_FIELDS.get(action, ()):
            raise DataError(f"A counter cannot be added to {field_name!r} of action {action!r}.")
        if counter not in V.COUNTERS:
            raise DataError(f"Unknown counter {counter!r}; use 1, 2 or 3.")
    for field_name, stat in effect.get("plus_stat", {}).items():
        if field_name not in V.COUNTER_FIELDS.get(action, ()):
            raise DataError(f"A stat cannot be added to {field_name!r} of action {action!r}.")
        if stat not in V.OWN_STATS:
            raise DataError(f"Unknown stat {stat!r}; use one of: {', '.join(V.OWN_STATS)}.")
        if stat in V.TARGET_STATS and action != V.BUFF:
            raise DataError("Only +attack/+health can add each target's own stat.")


# --- Each action's own values (its fields are already known to be there) ----
def _buff(effect):
    _stats("Buff")(effect)
    if V.WITH_KEYWORD in effect and effect[V.WITH_KEYWORD] not in V.KEYWORDS:
        raise DataError(f"Unknown keyword {effect[V.WITH_KEYWORD]!r} to look for.")
    if V.TIER_PARITY in effect and effect[V.TIER_PARITY] not in V.PARITIES:
        raise DataError(f"Tier must be 'odd' or 'even', got {effect[V.TIER_PARITY]!r}.")


def _stats(label, low=0):
    def check(effect):
        for stat in ("attack", "health"):
            if stat in effect:
                _check_int(f"{label} {stat}", effect[stat], low, V.MAX_STAT)
    return check


def _count(effect, high=V.MAX_SUMMON, label="Summon count"):
    _check_int(label, effect["count"], 1, high)


def _summon(effect):
    if not effect["minion"]:
        raise DataError("A summon effect must name the minion to summon.")
    if V.OVERFLOW in effect:
        _inner(effect[V.OVERFLOW], "A summon's 'no room' part must hold an effect.")
    if V.DISCARD_HAND in effect:
        _check_int("Cards to discard", effect[V.DISCARD_HAND], 1, V.HAND_SIZE)
    _count(effect)
    _stats("Summoned")(effect)


def _summon_from_hand(effect):
    _count(effect)
    if effect["pick"] not in V.HAND_PICKS:
        raise DataError(f"Unknown hand pick {effect['pick']!r}.")
    _stats("Hand minion")(effect)


def _summon_combined(effect):
    _count(effect)
    parts = effect["parts"]
    if not isinstance(parts, list) or len(parts) < 2 or not all(isinstance(p, str) and p for p in parts):
        raise DataError("A combined summon needs a list of at least two part minions.")


def _custom(effect):
    if not effect["script"]:
        raise DataError("A custom effect must name its effect file.")


def _grant(effect):
    _inner(effect["effect"], "A 'give an effect' must hold the effect to give.")


def _inner(given, missing):
    """An effect held inside another (given, or run when a summon has no room)."""
    if not isinstance(given, dict):
        raise DataError(missing)
    if given.get("action") == V.GRANT:
        raise DataError("An effect held by another effect cannot itself give effects.")
    validate_effect(given)


def _game_buff(effect):
    if not isinstance(effect["group"], str) or not effect["group"].strip():
        raise DataError("A 'this game' bonus must name a minion type, a minion or every minion.")
    _stats("This-game")(effect)


def _aura(effect, label="Aura"):
    """Attack and/or health to give (a missing one is 0); not both 0. A
    per-death aura may also name the group it counts."""
    _stats(label)(effect)
    if not effect.get("attack") and not effect.get("health"):
        raise DataError(f"{label} needs an attack or a health bonus.")
    group = effect.get("group", "x")
    if not isinstance(group, str) or not group.strip():
        raise DataError(f"{label} must count a named minion type or minion, or none.")
    if V.MAX_TIER_FIELD in effect:
        _check_int("Aura's highest tier", effect[V.MAX_TIER_FIELD], V.MIN_TIER, V.MAX_TIER)


def _hero_low(effect):
    """A low-hero-health aura: bonus, and the most hero health it still applies at."""
    _aura(effect, label="Low-health aura")
    _check_int("Hero health limit", effect["at_most"], 1, V.MAX_STAT)


def _grow_counter(effect):
    if effect["counter"] not in V.COUNTERS:
        raise DataError(f"Unknown counter {effect['counter']!r}; use 1, 2 or 3.")
    _check_int("Counter growth", effect["amount"], 1, V.MAX_STAT)


def _give_keyword(effect):
    if effect["keyword"] not in V.KEYWORD_CHOICES:
        raise DataError(f"Unknown keyword {effect['keyword']!r}.")
    if V.EXTRA_HITS in effect:
        if effect["keyword"] != V.DIVINE_SHIELD:
            raise DataError("Extra hits only go with divine shield.")
        _check_int("Extra hits", effect[V.EXTRA_HITS], 1, V.MAX_TIMES)


def _remove_keywords(effect):
    words = effect.get(V.KEYWORD_LIST, [V.TAUNT])
    if not isinstance(words, list) or not words:
        raise DataError("The keywords to remove must be a list of at least one (or left out: every bonus keyword).")
    for word in words:
        if word not in V.KEYWORDS:
            raise DataError(f"Unknown keyword {word!r} to remove.")


def _damage(effect):
    # 0 is fine when the owner's stat is added ("damage equal to its attack").
    low = 0 if "amount" in effect.get("plus_stat", {}) else 1
    _check_int("Damage amount", effect["amount"], low, V.MAX_STAT)


_VALUE_CHECKS = {
    V.SUMMON: _summon,
    V.BUFF: _buff,
    V.GIVE_KEYWORD: _give_keyword,
    V.DAMAGE: _damage,
    V.CUSTOM: _custom,
    V.GEM_BONUS: _stats("Gem"),
    V.SPELL_BONUS: _stats("Tavern spell"),
    V.REMOVE_KEYWORDS: _remove_keywords,
    V.SUMMON_DEAD: _count,
    V.SUMMON_RANDOM: _count,
    V.GET_RANDOM: _count,
    V.GET_CARDS: lambda e: _count(e, V.HAND_SIZE, "How many cards"),
    V.SUMMON_COMBINED: _summon_combined,
    V.SUMMON_FROM_HAND: _summon_from_hand,
    V.GAME_BUFF: _game_buff,
    V.GRANT: _grant,
    V.EXTRA_DEATHRATTLES: lambda e: _count(e, V.MAX_TIMES, "Extra times"),
    V.EXTRA_BATTLECRIES: lambda e: _count(e, V.MAX_TIMES, "Extra times"),
    V.COPY_DEATHRATTLES: lambda e: _count(e, V.BOARD_SIZE, "How many minions"),
    V.AURA_ATTACK: lambda e: _aura(e),
    V.AURA_PER_DEAD: lambda e: _aura(e, label="Per-death aura"),
    V.AURA_PER_HERO_DAMAGE: lambda e: _aura(e, label="Hero-damage aura"),
    V.AURA_HERO_LOW: _hero_low,
    V.SET_HEALTH: lambda e: _check_int("New health", e["amount"], 1, V.MAX_STAT),
    V.GROW_COUNTER: _grow_counter,
    V.SUMMON_COPY: _stats("Copy", low=1),
}  # actions not listed take only a target (checked above) or nothing


def validate_player_card(card):
    """Raise DataError unless the player card and its effects are usable."""
    if not card.name.strip():
        raise DataError("A player card needs a name.")
    if card.kind not in V.PLAYER_CARD_KINDS:
        raise DataError(f"Unknown player card kind {card.kind!r}.")
    for effect in card.effects:
        validate_effect(effect)
        if card.kind == V.ATTACHED:
            continue  # it acts as the minion it is attached to: any trigger or target
        if effect["trigger"] == V.ALWAYS and effect["action"] in V.PLAYER_ALWAYS_ACTIONS:
            continue  # an aura (trinket, quest reward): needs no minion to own it
        if effect["trigger"] not in V.PLAYER_TRIGGERS:
            raise DataError(f"A player card cannot use the trigger {V.TRIGGERS[effect['trigger']]!r} "
                            "(it needs the owner to be a minion).")
        if effect.get("target") in V.MINION_ONLY_TARGETS:
            raise DataError(f"A player card cannot target {V.TARGETS[effect['action']][effect['target']]!r}.")


def validate_minion(minion, known_types):
    """Raise DataError unless every field of the minion is usable."""
    if not minion.name.strip():
        raise DataError("A minion needs a name.")
    _check_int("Tier", minion.tier, V.MIN_TIER, V.MAX_TIER)
    _check_int("Attack", minion.attack, 0, V.MAX_STAT)
    _check_int("Health", minion.health, 1, V.MAX_STAT)
    if not isinstance(minion.pool, bool):
        raise DataError(f"'In the shop pool' must be true or false, got {minion.pool!r}.")
    for kind in minion.types:
        if kind not in known_types:
            raise DataError(f"Unknown minion type {kind!r}. Add it under Minion types first.")
    for keyword in minion.keywords:
        if keyword not in V.KEYWORDS:
            raise DataError(f"Unknown keyword {keyword!r}.")
    for effect in minion.effects:
        validate_effect(effect)


def validate_warband(warband):
    """Raise DataError unless the warband's own fields are usable."""
    if not warband.name.strip():
        raise DataError("A warband needs a name.")
    _check_int("Tier", warband.tier, V.MIN_TIER, V.MAX_TIER)
    if len(warband.slots) > V.BOARD_SIZE:
        raise DataError(f"A warband holds at most {V.BOARD_SIZE} minions.")
    if warband.build is not None and (not isinstance(warband.build, int) or warband.build < 1):
        raise DataError(f"A warband's game build must be a positive whole number, got {warband.build!r}.")
    for label, bonus in (("gem bonus", warband.gems), ("tavern spell bonus", warband.spell_bonus)):
        if bonus is None:
            continue
        if not isinstance(bonus, list) or len(bonus) != 2:
            raise DataError(f"A warband's {label} must be [attack, health], got {bonus!r}.")
        for value in bonus:
            _check_int(label.capitalize(), value, 0, V.MAX_STAT)
    for label, value in (("Hero health", warband.hero_health), ("Hero damage taken", warband.hero_damage)):
        if value is not None:
            _check_int(label, value, 0, V.MAX_STAT)
    if len(warband.hand) > V.HAND_SIZE:
        raise DataError(f"A hand holds at most {V.HAND_SIZE} minions.")
    for slot in warband.every_slot():
        if slot.attack is not None:
            _check_int("Attack", slot.attack, 0, V.MAX_STAT)
        if slot.health is not None:
            _check_int("Health", slot.health, 1, V.MAX_STAT)
        for keyword in slot.keywords or []:
            if keyword not in V.KEYWORDS:
                raise DataError(f"Unknown keyword {keyword!r}.")
        for item in slot.attached or []:
            _check_card_entry(item, ("card", "count", "values"))
    for item in warband.extras:
        _check_card_entry(item, ("card", "kind", "values"))


def _check_card_entry(item, needed):
    """An imported game card entry: a dict with these keys and whole-number values."""
    if not isinstance(item, dict) or any(key not in item for key in needed):
        raise DataError(f"Imported card entry needs {', '.join(needed)}: {item!r}")
    if item.get("kind") is not None and item["kind"] not in V.PLAYER_CARD_KINDS:
        raise DataError(f"Unknown player card kind {item['kind']!r}.")
    if not all(isinstance(v, int) for v in item["values"]):
        raise DataError(f"Imported card counters must be whole numbers: {item!r}")


def describe_effect(effect):
    """One plain line for an effect, e.g. 'Deathrattle: summon 2 x Rat'."""
    trigger, action = effect["trigger"], effect["action"]
    when = f"Avenge ({effect['avenge']})" if trigger == V.AVENGE else V.TRIGGERS[trigger]
    if effect.get(V.AVENGE_COUNTER):
        when = f"Avenge ({V.COUNTERS[effect[V.AVENGE_COUNTER]]} left, else {effect['avenge']})"
    if trigger == V.REACHES_ATTACK:
        when = f"Once this reaches {effect['at_least']} Attack"
    if effect.get("event_type"):
        when += f" [{effect['event_type']} only]"
    if effect.get(V.EVENT_TRIGGER):
        when += f" [only minions with '{V.TRIGGERS[effect[V.EVENT_TRIGGER]]}']"
    if effect.get(V.EACH_EXCESS):
        when += " [for each minion with no room]"
    if effect.get(V.FIRST):
        when += " [first: before the minions' Start of Combat]"
    who = V.TARGETS[action][effect["target"]] if action in V.TARGETS else ""
    only = f" of type {effect['type']}" if effect.get("type") else ""
    def number(field_name):
        counter = effect.get("counters", {}).get(field_name)
        stat = effect.get("plus_stat", {}).get(field_name)
        if counter and effect.get(V.LOGGED_AMOUNT):   # the log's counter replaces the number when it has one
            return (f"{V.COUNTERS[counter]} (else {effect.get(field_name, 0)})"
                    + (f"+{V.OWN_STATS[stat]}" if stat else ""))
        return (f"{effect.get(field_name, 0)}" + (f"+{V.COUNTERS[counter]}" if counter else "")
                + (f"+{V.OWN_STATS[stat]}" if stat else ""))
    if action == V.SUMMON:
        what = f"summon {effect['count']} x {effect['minion']}"
        if any(k in effect for k in ("attack", "health", "counters", "plus_stat")):
            what += f" as {number('attack')}/{number('health')}"
        if effect.get(V.KEEP_KEYWORDS):
            what += " with this minion's bonus keywords"
        if effect.get(V.DISCARD_HAND):
            what = f"discard your {effect[V.DISCARD_HAND]} right-most hand cards to " + what
        if effect.get(V.EXCEPT_SUMMONED):
            what += " (its deaths don't count)"
        if effect.get(V.ONLY_ONE):
            what += " (not while one is on the board; avenge stops counting then)"
        if V.OVERFLOW in effect:
            what += f"; each that does not fit: \"{describe_effect(effect[V.OVERFLOW])}\""
    elif action == V.BUFF:
        what = f"give {who}{only} +{number('attack')}/+{number('health')}"
        if effect.get(V.TAVERN_SPELL):
            what += " (a tavern spell: plus your tavern spell bonus)"
        if effect.get(V.WITH_KEYWORD):
            what += f" (only those with {effect[V.WITH_KEYWORD].replace('_', ' ')})"
        if effect.get(V.TIER_PARITY):
            what += f" (only {effect[V.TIER_PARITY]}-tier minions)"
    elif action == V.GIVE_KEYWORD:
        what = f"give {who}{only} {V.KEYWORD_CHOICES[effect['keyword']].lower()}"
        if V.EXTRA_HITS in effect:
            what += f" (one that already has it takes {effect[V.EXTRA_HITS]} more hits to break)"
    elif action == V.DAMAGE:
        what = f"deal {number('amount')} damage to {who}"
    elif action == V.PLAY_GEM:
        what = f"play a gem on {who}{only}"
    elif action == V.REMOVE_KEYWORDS:
        words = effect.get(V.KEYWORD_LIST)
        what = (f"remove {', '.join(w.replace('_', ' ') for w in words)} from {who}" if words
                else f"remove the bonus keywords of {who}")
    elif action == V.DESTROY:
        what = f"destroy {who}"
        if effect.get(V.RETURN_AFTER_LAST):
            what += "; after your last minion dies, exact copies come back"
        elif effect.get(V.RETURN_COPY):
            what += "; once there is space, an exact copy comes back"
    elif action == V.SUMMON_FROM_HAND:
        kind = f" {effect['type']}" if effect.get("type") else ""
        bonus = (f", after giving them +{effect.get('attack', 0)}/+{effect.get('health', 0)}"
                 if effect.get("attack") or effect.get("health") else "")
        what = (f"summon a copy of the {effect['count']} {V.HAND_PICKS[effect['pick']]}{kind}"
                f" minion(s) in your hand{bonus}")
    elif action == V.GET_RANDOM:
        kind = f" {effect['type']}" if effect.get("type") else ""
        what = f"get {effect['count']} random{kind} minion(s) from the shop pool into your hand"
    elif action == V.GET_CARDS:
        what = f"get {effect['count']} card(s) that do nothing in this fight by themselves"
    elif action == V.SUMMON_RANDOM:
        kind = f" {effect['type']}" if effect.get("type") else ""
        what = (f"summon {effect['count']} random{kind} minion(s) from the shop pool"
                + (" with a deathrattle" if effect.get(V.WITH_DEATHRATTLE) else "")
                + (" of your tavern tier" if effect.get(V.OWN_TIER) else ""))
    elif action == V.SUMMON_DEAD:
        kind = f" {effect['type']}" if effect.get("type") else ""
        what = (f"summon the first {effect['count']} friendly{kind} minion(s) that died this combat,"
                + (" as plain copies of the card" if effect.get(V.PLAIN) else " with their highest stats"))
    elif action == V.TRIGGER_DEATHRATTLES:
        what = f"set off the deathrattles of {who}{only}"
    elif action == V.SUMMON_COMBINED:
        what = (f"summon {effect['count']} minion(s) made of two random parts from "
                f"{', '.join(effect['parts'])}" + (", and get a copy" if effect.get(V.ALSO_GET) else ""))
    elif action == V.SPLIT_STATS:
        what = f"give this minion's stats split among {who}{only}, one point at a time at random"
    elif action == V.TRIGGER_BATTLECRIES:
        what = f"set off the battlecries of {who}{only}"
    elif action == V.GRANT:
        what = f"give {who}{only} \"{describe_effect(effect['effect'])}\""
    elif action == V.COPY_DEATHRATTLES:
        what = (f"gain the deathrattles of your {effect['count']} left-most deathrattle minion(s) "
                "(not other copies of this card)")
    elif action == V.BECOME_COPY:
        what = "become an exact copy of the minion to the left of this"
    elif action == V.GAIN_DEATHRATTLES:
        what = "gain the deathrattles of the minion that set it off"
    elif action == V.SET_HEALTH:
        what = f"set the health of {who}{only} to {effect['amount']}"
    elif action == V.SUMMON_COPY:
        what = f"summon a copy of {who}{only}, next to it"
        if "attack" in effect or "health" in effect:
            what += f", as {effect.get('attack', 'its')}/{effect.get('health', 'its')}"
    elif action == V.ATTACK_NOW:
        what = f"{who}{only} attack immediately"
    elif action == V.GROW_COUNTER:
        what = f"add {effect['amount']} to this card's {V.COUNTERS[effect['counter']]}"
    elif action == V.AURA_ATTACK:
        kind = f" {effect['type']}" if effect.get("type") else " minions"
        what = (f"your other{kind} have +{effect.get('attack', 0)}/+{effect.get('health', 0)} "
                "while this is on the board")
        if effect.get(V.MAX_TIER_FIELD):
            what += f" (only those of tier {effect[V.MAX_TIER_FIELD]} or lower)"
    elif action == V.AURA_PER_DEAD:
        group = effect.get("group", "minion")
        what = (f"this has +{effect.get('attack', 0)}/+{effect.get('health', 0)} for each friendly "
                f"{group} that died this combat")
    elif action == V.AURA_PER_HERO_DAMAGE:
        what = (f"this has +{effect.get('attack', 0)}/+{effect.get('health', 0)} for each damage "
                "your hero has taken this game")
    elif action == V.AURA_HERO_LOW:
        what = (f"this has +{effect.get('attack', 0)}/+{effect.get('health', 0)} while your hero "
                f"has {effect['at_most']} health or less")
    elif action == V.EXTRA_DEATHRATTLES:
        what = f"your deathrattles trigger {effect['count']} extra time{'s' if effect['count'] > 1 else ''}"
    elif action == V.EXTRA_BATTLECRIES:
        what = f"your battlecries trigger {effect['count']} extra time{'s' if effect['count'] > 1 else ''}"
    elif action == V.ALL_TYPES:
        what = "this minion has every minion type"
    elif action == V.GAME_BUFF:
        whose = "all your minions" if effect["group"] == V.EVERY_MINION else f"your {effect['group']}"
        what = f"give {whose} +{number('attack')}/+{number('health')} this game, wherever they are"
        if effect.get(V.TAVERN_SPELL):
            what += " (a tavern spell: plus your tavern spell bonus)"
        if effect.get(V.POOL_ONLY):
            what += " (minions there already have it; only later ones get it)"
    elif action == V.GEM_BONUS:
        what = f"gems give an extra +{number('attack')}/+{number('health')} this game"
    elif action == V.SPELL_BONUS:
        what = f"your tavern spells give an extra +{number('attack')}/+{number('health')} this game"
    else:
        what = f"custom effect '{effect['script']}'"
    times = effect.get("times", 1)
    limit = f" (at most {effect['limit']} per combat)" if effect.get("limit") else ""
    per_type = " for each of your minion types" if effect.get(V.PER_TYPE) else ""
    return f"{when}: {what}{per_type}" + (f" ({times} times)" if times > 1 else "") + limit
