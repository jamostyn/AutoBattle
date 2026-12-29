"""Reading Battlegrounds combats out of the game's own Power.log.

Read-only, one line at a time (logs reach hundreds of MB), keeping only a
small snapshot per combat. Line formats and tag names are documented in docs/DATA_FORMATS.md ("Power.log").
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace

from . import vocabulary as V
from .models import DataError

# Only the GameState lines are read; the log repeats everything as PowerTaskList lines.
LINE = re.compile(r"^D (?P<time>[\d:.]+) GameState\.DebugPrintPower\(\) - (?P<body>.*)$")
GAME_TYPE = re.compile(r"GameState\.DebugPrintGame\(\) - GameType=(\w+)")
# Which player name belongs to which PlayerID (two lines at the start of each game).
PLAYER_NAME = re.compile(r"GameState\.DebugPrintGame\(\) - PlayerID=(\d+), PlayerName=(.+?)\s*$")
# The game version, written just before GameType at the start of each game.
BUILD = re.compile(r"GameState\.DebugPrintGame\(\) - BuildNumber=(\d+)")
CREATE_GAME = re.compile(r"^\s*CREATE_GAME")
GAME_ENTITY = re.compile(r"^\s*GameEntity EntityID=")
PLAYER = re.compile(r"^\s*Player EntityID=\d+ PlayerID=(\d+) GameAccountId=\[hi=(\d+)")
# Base stats from the log: zones a NEW copy of a card is born in, and how
# often its creation values must be seen, all alike, before they count (shop copies agree per game;
# copies born on the board or copied from another minion carry buffs).
BASE_STAT_ZONES = ("SETASIDE", "HAND")
BASE_STAT_SIGHTINGS = 2
CREATE = re.compile(r"^\s*FULL_ENTITY - Creating ID=(\d+) CardID=(\S*)")
UPDATE = re.compile(r"^\s*(?:SHOW_ENTITY|CHANGE_ENTITY) - Updating Entity=(.+?) CardID=(\S*)")
TAG = re.compile(r"^\s+tag=(\w+) value=(\S+)")
CHANGE = re.compile(r"^\s*TAG_CHANGE Entity=(.+?) tag=(\w+) value=(\S+)")
BLOCK = re.compile(r"^\s*BLOCK_START BlockType=(\w+)")
REF_ID = re.compile(r"\bid=(\d+)")
REF_NAME = re.compile(r"entityName=(.*?) id=\d+ .*?cardId=(\S+)")

BATTLEGROUNDS = ("GT_BATTLEGROUNDS", "GT_BATTLEGROUNDS_FRIENDLY",
                 "GT_BATTLEGROUNDS_DUO", "GT_BATTLEGROUNDS_DUO_FRIENDLY")
DUOS_GAME_TYPES = ("GT_BATTLEGROUNDS_DUO", "GT_BATTLEGROUNDS_DUO_FRIENDLY")
# Duos player tags (docs/COMBAT_RULES.md "Duos"): they sit on
# the Player entity: first in its block at CREATE_GAME, then in TAG_CHANGE lines by player name. Every value is
# a Battlegrounds player number (1-8, the PLAYER_ID tag of that player's hero), not an entity or controller id.
TEAMMATE_TAG = "BACON_DUO_TEAMMATE_PLAYER_ID"            # your teammate
NEXT_OPPONENT_MATE_TAG = "NEXT_OPPONENT_TEAMMATE_PLAYER_ID"  # the teammate of the team you face (fights second)
NEXT_OPPONENT_TAG = "NEXT_OPPONENT_PLAYER_ID"            # the opponent whose board fights first
FIGHTS_FIRST_TAG = "BACON_DUO_PLAYER_FIGHTS_FIRST_NEXT_COMBAT"  # 1: your board enters first, 0: your teammate's
HERO_NUMBER_TAG = "PLAYER_ID"                            # on a hero: that player's number
COPIED_FROM_TAG = "COPIED_FROM_ENTITY_ID"                # on a board copy: the entity it copies
# On a Player entity, written when a board's real fight entities are built: the player number of the board
# that now fights for that side (first pair at the start of the fight, later boards when they enter).
COMBAT_BOARD_TAG = "BACON_CURRENT_COMBAT_PLAYER_ID"
HAND_MARK = "TB_BaconShopBadsongE"   # the enchantment on every HAND card in a board copy (minion or spell): not on the board
# The most damage a fight can deal, and whether that limit is on. Only the game itself carries these tags,
# written by name, by number or in its own block, so the tag alone is matched.
DAMAGE_CAP_TAG, DAMAGE_CAP_ON_TAG = "BACON_COMBAT_DAMAGE_CAP", "BACON_COMBAT_DAMAGE_CAP_ENABLED"
DAMAGE_CAP = re.compile(rf"tag=({DAMAGE_CAP_ON_TAG}|{DAMAGE_CAP_TAG}) value=(\d+)")
GAME_STATE_TAG, GAME_OVER = "STATE", "COMPLETE"   # the line TAG_CHANGE Entity=GameEntity tag=STATE value=COMPLETE
GAME_ENTITY_BLOCK = "game"   # where player_init keeps the GameEntity's own tags
# The game entity's step counter: shop turn n is 2n - 1, the fight after it 2n.
TURN_TAG = "TURN"
COMBAT_VIEW = "2"  # BOARD_VISUAL_STATE value while a combat is on screen (1 = shop)

# Log tag -> our keyword. POISONOUS is named as in HearthSim's
# python-hearthstone tag list.
LOG_KEYWORDS = {
    "TAUNT": V.TAUNT,
    "DIVINE_SHIELD": V.DIVINE_SHIELD,
    "POISONOUS": V.POISONOUS,
    "VENOMOUS": V.VENOMOUS,
    "WINDFURY": V.WINDFURY,
    "REBORN": V.REBORN,
    "STEALTH": V.STEALTH,
    "KEYWORD_RESILIENT": V.RESILIENT,
}

# Cards a player owns that are not minions, by log CARDTYPE -> plain kind.
# A "SPELL" in play is a hidden game-mode rule or a secret.
PLAYER_CARD_KINDS = {
    "HERO_POWER": V.HERO_POWER,
    "BATTLEGROUND_TRINKET": V.TRINKET,
    "BATTLEGROUND_ANOMALY": V.ANOMALY,
    "BATTLEGROUND_QUEST_REWARD": V.QUEST_REWARD,
    "SPELL": V.HIDDEN_RULE,
    "BATTLEGROUND_SPELL": V.SPELL,  # one played before combat waits as a secret (only those are in PLAYER_CARD_ZONES)
}
# An enchantment with a counter on the player itself (e.g. "+X this game").
PLAYER_ENCHANTMENT = V.PLAYER_ENCHANTMENT
PLAYER_CARD_ZONES = ("PLAY", "SECRET")
# Extra attack/health a player's gems give this game (0 = the base +1/+1).
# Kept on the player, named in TAG_CHANGE lines by player name; an opponent's
# player is renamed for each combat and pointed at that opponent's hero.
# A player card still locked ("unlocks on turn 7") shows this tag as 1 and
# does nothing in combat until it turns 0.
LOCKED_TAG = "LOCK_VISUAL"
GEM_TAGS = ("BACON_BLOODGEMBUFFATKVALUE", "BACON_BLOODGEMBUFFHEALTHVALUE")
# Extra attack/health a player's tavern spells give this game (same player tags as gems).
SPELL_TAGS = ("TAVERN_SPELL_ATTACK_INCREASE", "TAVERN_SPELL_HEALTH_INCREASE")
# Counters the game keeps on a card (e.g. a value that grows each turn).
VALUE_TAGS = ("TAG_SCRIPT_DATA_NUM_1", "TAG_SCRIPT_DATA_NUM_2", "TAG_SCRIPT_DATA_NUM_3")
# The card a player card makes or turns into, by card number (dbf id), e.g.
# which minion a hidden rule awakens. The importer names the player card after it.
VARIANT_TAG = "BACON_EVOLUTION_CARD_ID"
# A minion made of two parts names them by card number: the second part is
# the card it shows as, the first is its partner.
PART_TAGS = ("MODULAR_ENTITY_PART_1", "MODULAR_ENTITY_PART_2")


@dataclass
class LoggedMinion:
    card_id: str
    attack: int
    health: int
    keywords: list
    tier: int  # the card's tavern tier (TECH_LEVEL)
    values: list = field(default_factory=list)    # its own counters (VALUE_TAGS)
    attached: list = field(default_factory=list)  # {"card", "count", "values"}
    parts: list = field(default_factory=list)     # card numbers of its two parts (PART_TAGS), if made of parts
    creation: str = ""                            # set on import: the library minion made of those parts


@dataclass
class LoggedSide:
    tier: int
    hero_card: str
    minions: list = field(default_factory=list)
    hand: list = field(default_factory=list)          # LoggedMinion, left to right
    player_cards: list = field(default_factory=list)  # {"card", "kind", "values"}
    hero_health: int = 0                              # health left plus armor
    hero_armor: int = 0                               # the armor part of hero_health
    hero_damage: int = 0                              # damage taken this game (the hero's DAMAGE tag)
    gems: list = field(default_factory=lambda: [0, 0])  # extra +attack/+health per gem
    spell_bonus: list = field(default_factory=lambda: [0, 0])  # extra +attack/+health per tavern spell


@dataclass
class Combat:
    game: int       # 1 = first Battlegrounds game in this log
    number: int     # 1 = first combat of that game
    time: str       # clock time from the log line
    you: LoggedSide
    opponent: LoggedSide
    build: int | None = None  # game version (BuildNumber); None if the log did not say
    teams_unread: bool = False  # a Duos game whose teams/four boards could not be read: the numbers
                                # would be a solo fight, so the overlay must not show them as the team's odds
    base_stats: dict = field(default_factory=dict)  # card id -> [attack, health, tier] the game gives a new copy
                                                    # in this game (LogReader.base_stats); may differ from the card file
    damage_cap: int | None = None   # the most damage this fight can deal (None: no limit, or the log did not say)
    turn: int | None = None         # the game's turn (LogReader.game_turn); None: unknown, or a fight made by hand


@dataclass
class DuosCombat:
    """A Duos fight as logged: each team's two boards, in the order they enter the fight.
    you = (the board that enters first, the other); opponent = (the board that enters first, the other).
    Your side's order is the player tag BACON_DUO_PLAYER_FIGHTS_FIRST_NEXT_COMBAT
    (1: yours first), the opposing first board is NEXT_OPPONENT_PLAYER_ID's."""
    game: int
    number: int
    time: str
    you: tuple
    opponent: tuple
    build: int | None = None
    # Whether the log showed which board of each team enters first (else the odds weigh both orders equally).
    order_known_you: bool = False
    order_known_opponent: bool = False
    you_first: bool = True   # your own board is you[0] (False: your teammate's enters first)
    you_numbers: tuple = ()        # the player numbers of those boards, in the same order as `you`
    opponent_numbers: tuple = ()   # ... and as `opponent`
    # "" = read from the start copies. "fight start" / "board in" = the real fight entities of the boards
    # that have entered were read (LogReader._read_fight_boards; kept in LogReader.refined, memory only).
    stage: str = ""
    base_stats: dict = field(default_factory=dict)  # as Combat.base_stats
    damage_cap: int | None = None                   # as Combat.damage_cap
    turn: int | None = None                         # as Combat.turn


def _int(tags, name, default=0):
    try:
        return int(tags.get(name, default))
    except ValueError:
        return default


def _tier(tags, name):
    """A tavern tier tag, kept within the game's tiers."""
    return min(max(_int(tags, name, V.MIN_TIER), V.MIN_TIER), V.MAX_TIER)


def _player_card(entity):
    """One card a player owns (hero power, trinket, ...) as {"card", "kind", "values"[, "variant"]}."""
    tags = entity["tags"]
    card = {"card": entity["card"], "kind": PLAYER_CARD_KINDS[tags["CARDTYPE"]], "values": _values(tags)}
    if _int(tags, VARIANT_TAG):
        card["variant"] = _int(tags, VARIANT_TAG)
    return card


def _values(tags):
    """A card's counters, e.g. [3, 2]; [] when it has none. Counters past
    the second are kept only up to the last one in use (few cards use them)."""
    values = [_int(tags, tag) for tag in VALUE_TAGS]
    while len(values) > 2 and not values[-1]:
        values.pop()
    return values if any(values) else []


def _grouped(entities):
    """Attachments as {"card", "count", "values"}, identical ones counted once."""
    counts = Counter((e["card"], tuple(_values(e["tags"]))) for e in entities if e["card"])
    return [{"card": card, "count": n, "values": list(values)}
            for (card, values), n in sorted(counts.items())]


class LogReader:
    """Follows the game's objects through the log and snapshots each combat."""

    def __init__(self):
        self.combats = []
        self.duos = []         # DuosCombat, one per Duos fight whose four boards were told apart
        self.refined = []      # DuosCombat again, one more each time real fight entities were read (stage set)
        self.card_names = {}   # card id -> name, from every reference seen
        self.games = 0
        self._new_game()
        self.game_type = None
        self.build = None
        self.player_names = set()   # every player name seen in the log (never reset: records must not carry them)
        self.game_types = {}   # game number -> GameType, as written for that game
        self.finished = []     # numbers of the Battlegrounds games whose game-over line was seen, in order
        self.endings = {}      # game number -> your final place (PLAYER_LEADERBOARD_PLACE; 0 if not logged)

    def _new_game(self):
        self.entities = {}     # id -> {"id": id, "card": str, "tags": {}}
        self.me = None         # our PlayerID (the player with a real account)
        self.current = None    # entity that indented tag lines belong to
        self.names = {}        # PlayerID -> player name
        self.player_tags = {}  # player name -> {tag: value}, from TAG_CHANGE lines
        self.in_combat = False
        self.taken = True      # snapshot for this combat already taken
        self.view_indent = 0   # indent of the line that opened the combat view
        self.combat_number = 0
        self.unread = None     # a Duos combat's placeholder, kept while its boards are not yet read
        self.player_init = {}  # PlayerID -> {tag: value}, from the Player block at CREATE_GAME
        self._player_block = None  # PlayerID whose block's tag lines are being read
        self.copies = []       # entities created since this combat began (Duos: the four board copies)
        self._duos_now = None  # the Duos fight being read, with the real values taken so far
        self._fighting = set() # player numbers whose boards this combat's log has named as fighting now
        self._entered = []     # player numbers of boards whose real fight entities were just built
        self._teams_seen = set()  # you / opponent: whose first board has entered
        self._new_copy = None     # a minion just created, its creation tags still being read
        self.cap_tags = {}        # DAMAGE_CAP_TAG / DAMAGE_CAP_ON_TAG -> value now
        self.creation_stats = {}  # card id -> {(attack, health, tier): times seen at creation} (this game)

    def feed(self, line):
        named = PLAYER_NAME.search(line)
        if named:
            self.names[named.group(1)] = named.group(2)
            self.player_names.add(named.group(2))
            return
        build = BUILD.search(line)
        if build:
            self.build = int(build.group(1))
            return
        game_type = GAME_TYPE.search(line)
        if game_type:
            self.game_type = self.game_types[self.games] = game_type.group(1)
            return
        # Names come from every line, not only GameState ones: a new shop
        # minion is usually named first in a PowerTaskList or Options line
        # (a small fraction of a second later, against several seconds).
        if "entityName=" in line:
            for name, card in REF_NAME.findall(line):
                self.card_names.setdefault(card, name)
        match = LINE.match(line)
        if not match:
            return
        body = match.group("body")
        if CREATE_GAME.match(body):
            self.games += 1
            self._new_game()
            return
        cap = DAMAGE_CAP_TAG in body and DAMAGE_CAP.search(body)
        if cap:
            self.cap_tags[cap.group(1)] = cap.group(2)
        self._entity_line(body) or self._event_line(body, match.group("time"))

    def _entity_line(self, body):
        player = PLAYER.match(body)
        if player:
            if player.group(2) != "0":
                self.me = player.group(1)
            self.current = None
            self._player_block = player.group(1)
            return True
        if GAME_ENTITY.match(body):
            self.current, self._player_block = None, GAME_ENTITY_BLOCK
            return True
        created = CREATE.match(body)
        if created:
            self._note_creation()
            self.current = self._new_copy = int(created.group(1))
            self._player_block = None
            entity = self.entities[self.current] = {"id": self.current, "card": created.group(2), "tags": {}}
            if self.in_combat and not self.taken and self.game_type in DUOS_GAME_TYPES:
                self.copies.append(entity)
            return True
        updated = UPDATE.match(body)
        if updated:
            self._note_creation()
            self._player_block = None
            self.current = self._ref(updated.group(1))
            entity = self.entities.setdefault(self.current, {"id": self.current, "card": "", "tags": {}})
            entity["card"] = updated.group(2) or entity["card"]
            return True
        tag = TAG.match(body)
        if tag and self._player_block is not None:
            self.player_init.setdefault(self._player_block, {})[tag.group(1)] = tag.group(2)
            return True
        if tag and self.current in self.entities:
            entity = self.entities[self.current]
            entity["tags"][tag.group(1)] = tag.group(2)
            if tag.group(1) == "ZONE" and "born" not in entity:
                entity["born"] = tag.group(2)   # the zone it was created in (a board copy is born SETASIDE)
            return True
        return False

    def _note_creation(self):
        """Count the stats and tier a minion was just created with, once its creation tags are read.
        Only new copies of a card: born in the shop's set-aside zone or a hand (a minion born on the board
        in a fight may be summoned already buffed), never a copy of another minion."""
        entity = self.entities.get(self._new_copy)
        self._new_copy = None
        if entity is None or not entity["card"]:
            return
        tags = entity["tags"]
        if tags.get("CARDTYPE") != "MINION" or "COPIED_FROM_ENTITY_ID" in tags \
                or entity.get("born") not in BASE_STAT_ZONES:
            return
        seen = self.creation_stats.setdefault(entity["card"], {})
        key = (_int(tags, "ATK"), _int(tags, "HEALTH"), _int(tags, "TECH_LEVEL"))
        seen[key] = seen.get(key, 0) + 1

    def damage_cap(self):
        """The most damage a fight starting now can deal; None if the limit is off or was never logged."""
        return _int(self.cap_tags, DAMAGE_CAP_TAG) or None if _int(self.cap_tags, DAMAGE_CAP_ON_TAG) else None

    def game_turn(self):
        """The game's turn as card texts count it (a turn's own fight included); None if the log never said."""
        steps = _int(self.player_init.get(GAME_ENTITY_BLOCK, {}), TURN_TAG)
        return (steps + 1) // 2 or None

    def base_stats(self):
        """card id -> [attack, health, tier] for cards whose new copies this game were seen at least
        BASE_STAT_SIGHTINGS times, all alike (one buffed or odd copy among them: none for that card)."""
        self._note_creation()   # a creation whose tags were the last lines read
        return {card: list(next(iter(seen))) for card, seen in self.creation_stats.items()
                if len(seen) == 1 and next(iter(seen.values())) >= BASE_STAT_SIGHTINGS}

    def _event_line(self, body, time):
        self._player_block = None
        self._note_creation()
        changed = CHANGE.match(body)
        if changed:
            self.current = None
            ref, tag, value = self._ref(changed.group(1)), changed.group(2), changed.group(3)
            if ref == "GameEntity" and tag == "BOARD_VISUAL_STATE":
                self.in_combat = value == COMBAT_VIEW
                if not self.in_combat and self.unread is not None and not self.taken:
                    self.combats.append(self.unread)   # the combat ended without its teams ever being read
                    self.taken = True
                self.unread = None
                self._duos_now, self._entered, self._teams_seen = None, [], set()
                self._fighting = set()
                if self.in_combat:
                    self.copies = []
                    self.combat_number += 1
                    self.taken = False
                    self.view_indent = len(body) - len(body.lstrip())
            elif ref == "GameEntity" and tag == TURN_TAG:
                self.player_init.setdefault(GAME_ENTITY_BLOCK, {})[tag] = value
            elif ref == "GameEntity" and tag == GAME_STATE_TAG and value == GAME_OVER:
                self._game_over()
            elif ref in self.entities:
                self.entities[ref]["tags"][tag] = value
            elif isinstance(ref, str) and ref != "GameEntity":
                self.player_tags.setdefault(ref, {})[tag] = value  # a player, by name
                if tag == COMBAT_BOARD_TAG and self.in_combat:
                    self._fighting.add(value)
                    if self.game_type in DUOS_GAME_TYPES:
                        self._entered.append(value)   # this board's real fight entities are being built
            return
        if BLOCK.match(body):
            self.current = None
            indent = len(body) - len(body.lstrip())
            # The first action after both boards exist comes before any
            # start-of-combat effect: that is the board to simulate from.
            # Only an action at the combat's own level counts: the game builds a
            # board inside a block, with nested blocks between its minions, and
            # a snapshot there would miss the rest.
            nested = indent > self.view_indent
            if self.in_combat and not self.taken and not nested:
                self._try_snapshot(time, outermost=indent == 0)
            # The same for the real fight entities: the game builds a board's real minions inside one
            # block (or one sub-spell) and the first top-level block after it is where start of combat
            # begins.
            if self._entered and indent == 0:
                self._read_fight_boards()

    def _game_over(self):
        """The game's own end line (once per game, after the last fight's result)."""
        if self.game_type in BATTLEGROUNDS and self.games not in self.finished:
            self.finished.append(self.games)
            self.game_types[self.games] = self.game_type   # (a GameType line can come before its CREATE_GAME)
            heroes = self._owned(self.me, ("HERO",)) if self.me is not None else []
            self.endings[self.games] = _int(heroes[0]["tags"], "PLAYER_LEADERBOARD_PLACE") if heroes else 0

    @staticmethod
    def _ref(text):
        found = REF_ID.search(text)
        if found:
            return int(found.group(1))
        return int(text) if text.isdigit() else text

    def _is_minion(self, entity_id):
        entity = self.entities.get(entity_id)
        return bool(entity) and entity["tags"].get("CARDTYPE") == "MINION"

    def _owned(self, controller, card_types, zones=("PLAY",)):
        return [e for e in self.entities.values()
                if e["tags"].get("CARDTYPE") in card_types and e["tags"].get("ZONE") in zones
                and e["tags"].get("CONTROLLER") == controller]

    def _minion(self, entity, attached):
        tags = entity["tags"]
        return LoggedMinion(
            card_id=entity["card"],
            attack=max(_int(tags, "ATK"), 0),
            health=_int(tags, "HEALTH") - _int(tags, "DAMAGE"),
            keywords=[ours for tag, ours in LOG_KEYWORDS.items() if _int(tags, tag) > 0],
            tier=_tier(tags, "TECH_LEVEL"),
            values=_values(tags),
            attached=_grouped(attached.get(entity["id"], [])),
            parts=[_int(tags, t) for t in PART_TAGS] if all(_int(tags, t) for t in PART_TAGS) else [],
        )

    def _side(self, controller):
        by_position = lambda e: _int(e["tags"], "ZONE_POSITION")
        heroes = self._owned(controller, ("HERO",))
        hero = heroes[0] if heroes else {"card": "", "tags": {}}
        minions = sorted(self._owned(controller, ("MINION",)), key=by_position)
        hand = sorted(self._owned(controller, ("MINION",), ("HAND",)), key=by_position)
        # Enchantments hang on what their ATTACHED tag names. One on a minion
        # in play or in hand belongs to it; any other one with a counter is
        # the player's (e.g. a "+1 Attack this game" kept on the player).
        attached = defaultdict(list)
        minion_ids = {e["id"] for e in minions + hand}
        player_enchantments = []
        for e in self._owned(controller, ("ENCHANTMENT",)):
            host = _int(e["tags"], "ATTACHED", -1)
            if host in minion_ids:
                attached[host].append(e)
            elif _values(e["tags"]) and not self._is_minion(host):
                # On a minion elsewhere (set aside, dead): neither its slot's nor the player's.
                player_enchantments.append(e)
        player_cards = [_player_card(e) for e in self._owned(controller, PLAYER_CARD_KINDS, PLAYER_CARD_ZONES)
                        if e["card"] and e["tags"].get(LOCKED_TAG) != "1"]
        player_cards += [{"card": a["card"], "kind": PLAYER_ENCHANTMENT, "values": a["values"]}
                         for a in _grouped(player_enchantments)]
        return LoggedSide(
            gems=self._player_values(controller, hero, GEM_TAGS),
            spell_bonus=self._player_values(controller, hero, SPELL_TAGS),
            tier=_tier(hero["tags"], "PLAYER_TECH_LEVEL"),
            hero_card=hero["card"],
            minions=[self._minion(e, attached) for e in minions],
            hand=[self._minion(e, attached) for e in hand],
            player_cards=player_cards,
            hero_health=_int(hero["tags"], "HEALTH") - _int(hero["tags"], "DAMAGE")
            + _int(hero["tags"], "ARMOR"),
            hero_armor=_int(hero["tags"], "ARMOR"),
            hero_damage=_int(hero["tags"], "DAMAGE"),
        )

    def _player_values(self, controller, hero, tags):
        """The side's player tags (e.g. the gem bonus). The player whose
        HERO_ENTITY is this side's hero owns them; for you, your own name
        also works. 0s if unknown."""
        hero_id = str(hero.get("id", ""))
        owner = next((tags for tags in self.player_tags.values()
                      if hero_id and tags.get("HERO_ENTITY") == hero_id), None)
        if owner is None and controller == self.me:
            owner = self.player_tags.get(self.names.get(controller), None)
        return [_int(owner or {}, tag) for tag in tags]

    def _other_player(self):
        """Who fights you (a PlayerID): the owner of the other side's minions in play, else (its board is
        empty) of the other hero in play; None if neither is there."""
        for kind in ("MINION", "HERO"):
            others = {e["tags"].get("CONTROLLER") for e in self.entities.values()
                      if e["tags"].get("CARDTYPE") == kind and e["tags"].get("ZONE") == "PLAY"} - {self.me, None}
            if others:
                return min(others)
        return None

    def _boards_built(self, outermost):
        """Whether a side without minions really has none, rather than being unwritten yet. The log names both
        boards as fighting now (COMBAT_BOARD_TAG: your number and the other player's) and builds them inside
        that same action, so at the next outermost action everything is there."""
        return outermost and self.me in self._fighting and len(self._fighting) > 1

    def _try_snapshot(self, time, outermost=False):
        if self.game_type not in BATTLEGROUNDS or self.me is None:
            return
        if self.game_type in DUOS_GAME_TYPES:
            self._try_duos(time)
            return
        other = self._other_player()
        if other is None:
            return
        if not (self._owned(self.me, ("MINION",)) and self._owned(other, ("MINION",))) \
                and not self._boards_built(outermost):
            return  # a side shows no minions (yet): wait for the next action
        self.taken = True
        self.combats.append(Combat(self.games, self.combat_number, time, self._side(self.me),
                                   self._side(other), self.build, base_stats=self.base_stats(),
                                   damage_cap=self.damage_cap(), turn=self.game_turn()))

    def _try_duos(self, time):
        """A Duos fight counts only with all four boards read; until then (the copies still being
        written, a tag missing) try again at the next action, so a half-read start never becomes a
        solo fight shown as the team's odds. If the combat ends unread, a flagged placeholder is kept."""
        duos = self._duos(time)
        if duos is None:
            empty = LoggedSide(V.MIN_TIER, "")
            self.unread = self.unread or Combat(self.games, self.combat_number, time, empty, empty,
                                                self.build, teams_unread=True)
            return
        self.taken = True
        self.duos.append(duos)
        self._duos_now = duos
        mine = duos.you[0] if duos.you_first else duos.you[1]
        self.combats.append(Combat(self.games, self.combat_number, time, mine, duos.opponent[0], self.build,
                                   turn=duos.turn))

    def player_tag(self, controller, tag):
        """A player's own tag: the latest change (written by player name), else the value in the
        Player block at CREATE_GAME; None if neither exists."""
        changed = self.player_tags.get(self.names.get(controller), {}).get(tag)
        return changed if changed is not None else self.player_init.get(controller, {}).get(tag)

    def _hero_tag(self, number, tag):
        """A tag on a player's own hero entity, the one made first (later ones are this game's board copies
        of it); None if that hero does not carry the tag."""
        hero = self.leaderboard_hero(number)
        return hero["tags"].get(tag) if hero is not None else None

    def leaderboard_hero(self, number):
        """A player's own hero object: the first made with that player number (PLAYER_ID; later ones are
        fight copies of it). The game keeps its health, tier and place current all game (opponents.py).
        None if there is none."""
        number = str(number)
        heroes = [e for e in self.entities.values()
                  if e["tags"].get("CARDTYPE") == "HERO" and e["tags"].get(HERO_NUMBER_TAG) == number]
        return min(heroes, key=lambda e: e["id"]) if heroes else None

    def player_numbers(self):
        """Every player number a hero object carries in this game."""
        return sorted({int(e["tags"][HERO_NUMBER_TAG]) for e in self.entities.values()
                       if e["tags"].get("CARDTYPE") == "HERO" and e["tags"].get(HERO_NUMBER_TAG, "").isdigit()})

    def _fights_first(self, mate):
        """Whether your board enters first ("1") or your teammate's ("0"); None if the log never said.
        Your player's tag, else (after a reconnect the game's dump of a player leaves out a 0, so your own
        tag is missing, but the heroes carry the same flag): you if your hero says 1, your teammate first if
        the teammate's hero says 1."""
        first = self.player_tag(self.me, FIGHTS_FIRST_TAG)
        if first is not None:
            return first
        mine = self._hero_tag(self.me, FIGHTS_FIRST_TAG)
        if mine is not None:
            return mine
        return "0" if self._hero_tag(mate, FIGHTS_FIRST_TAG) == "1" else None

    def _copy_groups(self):
        """The board copies the game writes at the start of a Duos combat:
        for each of the other three players a hero (CONTROLLER = you, born SETASIDE, with PLAYER_ID = that
        player's number) followed by its hero power, trinkets, then that player's hand cards (each carries
        a HAND_MARK enchantment) and board minions, in creation order; then your own minions (copies of
        minions you already own, no hero). Returns ({player number: (hero entity, cards, board minions,
        hand minions)}, your own board minion copies)."""
        copies = [e for e in self.copies if e.get("born") == "SETASIDE" and e["tags"].get("CONTROLLER") == self.me]
        in_hand = {_int(e["tags"], "ATTACHED", -1) for e in self.copies if e["card"] == HAND_MARK}
        groups, mine, group = {}, [], None
        for e in copies:
            tags = e["tags"]
            kind = tags.get("CARDTYPE")
            if kind == "HERO" and HERO_NUMBER_TAG in tags:
                group = groups[tags[HERO_NUMBER_TAG]] = (e, [], [], [])
            elif kind == "MINION":
                source = self.entities.get(_int(tags, COPIED_FROM_TAG, -1))
                if source is not None and source["tags"].get("CONTROLLER") == self.me:
                    if e["id"] not in in_hand:   # a copy of a minion you own
                        mine.append((_int(source["tags"], "ZONE_POSITION"), e))
                elif group is not None:
                    group[3 if e["id"] in in_hand else 2].append(e)
            elif kind in PLAYER_CARD_KINDS and group is not None and e["id"] not in in_hand \
                    and tags.get(LOCKED_TAG) != "1" and e["card"]:
                group[1].append(e)
        return groups, [e for _, e in sorted(mine, key=lambda pair: pair[0])]

    def _copy_minions(self, minions):
        """LoggedMinions for board copies; their enchantments are the ones whose ATTACHED tag names them."""
        ids = {e["id"] for e in minions}
        attached = defaultdict(list)
        for e in self.entities.values():
            tags = e["tags"]
            host = _int(tags, "ATTACHED", -1)
            if host in ids and tags.get("CARDTYPE") == "ENCHANTMENT" \
                    and tags.get("ZONE") not in ("GRAVEYARD", "REMOVEDFROMGAME"):
                attached[host].append(e)
        return [self._minion(e, attached) for e in minions]

    def _copy_side(self, group):
        """One other player's board as it begins the fight, from its copies."""
        hero, cards, minions, hand = group
        tags = hero["tags"]
        return LoggedSide(
            tier=_tier(tags, "PLAYER_TECH_LEVEL"),
            hero_card=hero["card"],
            minions=self._copy_minions(minions),
            hand=self._copy_minions(hand),
            player_cards=[_player_card(e) for e in cards],
            hero_health=_int(tags, "HEALTH") - _int(tags, "DAMAGE") + _int(tags, "ARMOR"),
            hero_armor=_int(tags, "ARMOR"),
            hero_damage=_int(tags, "DAMAGE"),
        )

    def _duos(self, time):
        """The four boards of a Duos fight, or None if they can't all be read yet.
        Your teammate, the opponent whose board fights first and its teammate
        are named by your player tags (values: player numbers); each board is read from its copy (_copy_groups).
        Order a team's boards enter: yours by BACON_DUO_PLAYER_FIGHTS_FIRST_NEXT_COMBAT (1: you first,
        0: your teammate), the opposing team's: NEXT_OPPONENT_PLAYER_ID's board first."""
        mate = self.player_tag(self.me, TEAMMATE_TAG)
        facing = self.player_tag(self.me, NEXT_OPPONENT_TAG)
        facing_mate = self.player_tag(self.me, NEXT_OPPONENT_MATE_TAG)
        groups, mine = self._copy_groups()
        if not all(p in groups for p in (mate, facing, facing_mate)) or len({mate, facing, facing_mate}) < 3:
            return None
        my_side = self._side(self.me)
        my_side.minions = self._copy_minions(mine)
        mate_side = self._copy_side(groups[mate])
        first = self._fights_first(mate)
        you_first = first != "0"
        return DuosCombat(self.games, self.combat_number, time,
                          (my_side, mate_side) if you_first else (mate_side, my_side),
                          (self._copy_side(groups[facing]), self._copy_side(groups[facing_mate])),
                          self.build, first in ("0", "1"), True, you_first,
                          (self.me, mate) if you_first else (mate, self.me), (facing, facing_mate),
                          base_stats=self.base_stats(), damage_cap=self.damage_cap(), turn=self.game_turn())

    # --- the real fight entities (Duos) -------------------------------------------------------------
    # The start copies are what the game shows before the fight. The real fight minions are made from them
    # a few seconds later (the first pair at the start of the fight, each later board when it enters) and
    # carry what the copies leave out. Read at the first
    # top-level block after they are built (before any start-of-combat effect), the real minion differs from
    # its copy only in (a) player-level enchantments of other players (a blank placeholder in the copies,
    # revealed on entry, e.g. "+X attack to all your Undead"), (b) "wherever this is" values that depend on
    # the hero's or the team's state, (c) counters that grew since the copy (TAG_SCRIPT_DATA_NUM_*); nothing
    # else (keywords, enchantments, the cards: equal) and none of the start-of-combat results, which come later.
    def _placeholder_owners(self):
        """Copy entity id -> number of the player whose group it was written in. A blank copy inside another
        player's group is that player's hidden enchantment; the real one appears when its board enters."""
        owners, current = {}, None
        for e in self.copies:
            tags = e["tags"]
            if tags.get("CARDTYPE") == "HERO" and HERO_NUMBER_TAG in tags and e.get("born") == "SETASIDE" \
                    and tags.get("CONTROLLER") == self.me:
                current = tags[HERO_NUMBER_TAG]
            owners[e["id"]] = current
        return owners

    def _revealed_enchantments(self, number):
        """Player-level enchantments (with counters, on no minion) of the player `number`, as player cards."""
        owners = self._placeholder_owners()
        found = [e for e in self.entities.values()
                 if e["tags"].get("CARDTYPE") == "ENCHANTMENT" and e["tags"].get("ZONE") == "PLAY"
                 and owners.get(_int(e["tags"], COPIED_FROM_TAG, -1)) == number
                 and not self._is_minion(_int(e["tags"], "ATTACHED", -1)) and _values(e["tags"])]
        return [{"card": a["card"], "kind": PLAYER_ENCHANTMENT, "values": a["values"]} for a in _grouped(found)]

    def _take_real(self, minion, real):
        """The copy's minion with the real one's attack, health and counters (the copy's own if no real one)."""
        if real is None:
            return minion
        tags = real["tags"]
        return replace(minion, attack=max(_int(tags, "ATK"), 0), health=_int(tags, "HEALTH") - _int(tags, "DAMAGE"),
                       values=_values(tags))

    def _read_fight_boards(self):
        """Boards whose real fight entities were just built: take their real values into a refined copy of
        this Duos fight (kept in self.refined). The first pair also tells which board of each team enters
        first (the tag names the board that fights). Waits (keeps the list) while the start copies are unread."""
        base = self._duos_now
        if base is None:
            return
        entered, self._entered = list(dict.fromkeys(self._entered)), []
        groups, mine = self._copy_groups()
        twins = {}
        for e in self.entities.values():
            source = e["tags"].get(COPIED_FROM_TAG, "")
            if source.isdigit() and e["tags"].get("CARDTYPE") == "MINION" and e["tags"].get("ZONE") == "PLAY":
                twins.setdefault(int(source), e)
        first_look = not self._teams_seen
        teams = {"you": [list(base.you), list(base.you_numbers)],
                 "opponent": [list(base.opponent), list(base.opponent_numbers)]}
        known = {"you": base.order_known_you, "opponent": base.order_known_opponent}
        for number in entered:
            team = next((t for t, (_, numbers) in teams.items() if number in numbers), None)
            if team is None:
                continue
            sides, numbers = teams[team]
            if team not in self._teams_seen:   # the first board of this team in the fight: this is the order
                self._teams_seen.add(team)
                known[team] = True
                if number != numbers[0]:
                    sides.reverse()
                    numbers.reverse()
            index = numbers.index(number)
            copies = mine if number == self.me else groups[number][2] if number in groups else []
            if len(copies) != len(sides[index].minions):
                continue
            real = [self.entities.get(_int(c["tags"], COPIED_FROM_TAG, -1)) if number == self.me
                    else twins.get(c["id"]) for c in copies]
            extra = [] if number == self.me else self._revealed_enchantments(number)
            minions = [self._take_real(m, r) for m, r in zip(sides[index].minions, real)]
            sides[index] = replace(sides[index], minions=minions, player_cards=[*sides[index].player_cards, *extra])
        now = replace(
            base, you=tuple(teams["you"][0]), opponent=tuple(teams["opponent"][0]),
            you_numbers=tuple(teams["you"][1]), opponent_numbers=tuple(teams["opponent"][1]),
            order_known_you=known["you"], order_known_opponent=known["opponent"],
            you_first=teams["you"][1][0] == self.me)
        self._duos_now = now
        if self._shown(now) != self._shown(base):   # else nothing differed: a new run would only repeat itself
            self._duos_now = replace(now, stage="fight start" if first_look else "board in")
            self.refined.append(self._duos_now)

    @staticmethod
    def _shown(duos):
        """What a fight's odds depend on in the log's own numbers (not the enchantments handed to the sides:
        most player enchantments, e.g. the shop's, do nothing in a fight)."""
        return ([[(m.attack, m.health, tuple(m.values)) for m in side.minions] for side in (*duos.you, *duos.opponent)],
                duos.you_numbers, duos.opponent_numbers, duos.order_known_you, duos.order_known_opponent)


def read_combats(path):
    """All Battlegrounds combats in one Power.log, plus card id -> name as seen in it.
    A combat with an empty board counts too; one whose boards the log never finished writing is left out."""
    reader = LogReader()
    try:
        with open(path, encoding="utf-8", errors="replace") as log:
            for line in log:
                reader.feed(line)
    except OSError as err:
        raise DataError(f"Could not read the game log {path}: {err}") from err
    return reader.combats, reader.card_names
