"""A whole Battlegrounds game, turn by turn, read from Power.log: the
taverns you saw, what you bought and sold, when you levelled, who you
fought, the boards, the attacks and who won. Read only; no window.

How the log shows the shop phase (checked on the owner's logs, 2026-12-10):
- Your shop actions are POWER blocks by button cards: buy, buy a spell,
  sell, refresh, and one "tavern tier N" button per level-up. One refresh
  click can write up to three refresh blocks, so refreshes are counted by
  the new taverns that follow them. The block's
  Target names the minion bought or sold.
- The tavern's minions are minions in play controlled by someone other than
  you, outside combat (the innkeeper). A refresh replaces them with new
  objects. Its spell is a BATTLEGROUND_SPELL kept the same way.
- The heroes you are offered are put in your hand at the game's start (4
  in one log read by eye). Their "can be drafted" tag is not kept on all of
  them, so any hero of yours seen in your hand before the first fight counts.
- Only your own shop phase is in your log; opponents' are not. What it does tell about every player
  (health, tier, place, hero power) and your gold at each refresh: opponents.py.
- At the end of a fight the winner's hero attacks the loser's hero.
"""

import re
from dataclasses import dataclass, field

from . import opponents
from .game_stream import Streams
from .turn_events import TurnEvents
from .board_now import Seen, tavern_entities, tavern_spell_entities
from .game_log import BATTLEGROUNDS, LINE, LogReader, _int

# Button cards behind each shop action (prefix of the button's card id).
BUY_PREFIXES = ("TB_BaconShop_DragBuy",)          # includes the spell-buying button
SELL_PREFIXES = ("TB_BaconShop_DragSell",)
REFRESH_PREFIXES = ("TB_BaconShop_8p_Reroll",)
LEVEL_UP = re.compile(r"TB_BaconShopTechUp0?(\d+)")

ACTION = re.compile(r"^\s*BLOCK_START BlockType=POWER Entity=\[[^\]]*?cardId=(\S+) [^\]]*\]"
                    r".*? Target=(\[[^\]]*\]|\S+)")
ATTACK = re.compile(r"^\s*BLOCK_START BlockType=ATTACK Entity=(\[[^\]]*\]|\S+)")
DEFENDER = re.compile(r"tag=PROPOSED_DEFENDER value=(\d+)")
TARGET = re.compile(r"entityName=(.*?) id=(\d+) .*?cardId=(\S*)")


@dataclass(frozen=True)
class Minion:
    """A minion on a board at one moment."""
    name: str
    card_id: str
    attack: int
    health: int


@dataclass
class Turn:
    number: int                                    # 1 = your first turn of the game
    tier: int = 1                                  # your tavern tier when the turn ended
    taverns: list = field(default_factory=list)    # each a list of Seen minions, in the order seen
    tavern_spells: list = field(default_factory=list)  # the spells of each tavern above (lists of Seen)
    bought: list = field(default_factory=list)     # Seen
    sold: list = field(default_factory=list)       # Seen
    levelled_to: list = field(default_factory=list)  # tiers reached this turn
    refreshes: int = 0
    warband: list = field(default_factory=list)    # Minion, your board as the fight began
    opponent: str = ""                             # the opponent's hero name
    opponent_warband: list = field(default_factory=list)
    attacks: list = field(default_factory=list)    # (attacker Minion, defender Minion, "you"/"opponent")
    result: str = ""                               # "won", "lost", "tie", or "" if not seen
    damage: int = 0                                # damage the winner's hero dealt
    combat_number: int = 0                         # this combat in LogReader's count (0: none)
    lobby: list = field(default_factory=list)      # opponents.Rival: every player as this turn's fight began
    opponent_player: int = 0                       # the log's number of the player you fought (0: unknown)
    refresh_log: list = field(default_factory=list)  # [gold before or None, your tier], one per counted refresh
    events: list = field(default_factory=list)     # every shop-phase step in order (turn_events.py; dicts)
    start: dict = field(default_factory=dict)      # board, hand, gold, player and hero tags at the turn's start
    end: dict = field(default_factory=dict)        # the same as the fight begins


@dataclass
class GameStory:
    number: int                  # 1 = first Battlegrounds game in this log
    hero: str = ""               # your hero's name
    hero_options: list = field(default_factory=list)  # names of the heroes you were offered
    turns: list = field(default_factory=list)

    def title(self):
        last = self.turns[-1] if self.turns else None
        reached = f", tier {last.tier}" if last else ""
        return f"Game {self.number}: {self.hero or '?'} ({len(self.turns)} turns{reached})"


class StoryReader(LogReader):
    """The normal reader, plus each game's turns. Feed it one line at a time."""

    def __init__(self, keep_lines=False):
        self.stories = []
        self.streams = Streams() if keep_lines else None   # every line of each game (game_stream.py)
        self.steps = TurnEvents(self)
        self._time = ""
        self.turn = None     # the Turn being filled
        self.story = None
        self._pending_attack = None
        self._tavern_ids = frozenset()       # the tavern last noted
        self._refresh_seen = False           # a refresh block since the last new tavern
        self._tavern_due = False             # look at the tavern once the current action ends
        self._boards_taken = False           # this fight's boards are in the turn (empty ones too)
        self._options = []                   # offered hero entities (named at the first fight)
        self._refresh_gold = [None, 0]       # your gold and tier when the refresh being made was clicked
        super().__init__()

    def _new_game(self):
        super()._new_game()
        if getattr(self, "stories", None) is None:
            return  # called from LogReader.__init__ before our fields exist
        self.story = None
        self.turn = None
        self._tavern_ids, self._refresh_seen = frozenset(), False
        self.steps.open = None
        self._options = []  # offered hero entities, named when the first fight starts

    # --- following the log -------------------------------------------------
    def feed(self, line):
        was_combat = self.in_combat
        super().feed(line)
        if self.streams is not None:
            self.streams.add(line, self.games)
        if self.game_type not in BATTLEGROUNDS or self.me is None:
            return
        match = LINE.match(line)
        if not match:
            return
        if self.story is None:
            self.story = GameStory(self.games)
            self.stories.append(self.story)
            self.turn = Turn(1)
            self.story.turns.append(self.turn)
        body, self._time = match.group("body"), match.group("time")
        if self.combat_number == 0:
            self._note_hero_option()
        if self.in_combat and not was_combat:
            self._combat_starts()
        elif was_combat and not self.in_combat:
            self._combat_ends()
        if self.in_combat:
            self._follow_fight(body)
        else:
            self._follow_shop(body)

    def _follow_shop(self, body):
        if self._tavern_due and body.startswith(("BLOCK_START", "BLOCK_END", "TAG_CHANGE")):
            # At the top level after an action: look until a new tavern is in
            # place, so one shows even if you never act again this turn.
            self._tavern_due = not self._note_tavern()
        self.steps.line(body, self._time, self.turn)
        action = ACTION.match(body)
        if not action:
            return
        self._tavern_due = True
        button, target = action.group(1), TARGET.search(action.group(2))
        self._note_tavern()  # the tavern as it stood when you acted
        seen = Seen(target.group(1), target.group(3)) if target else None
        if button.startswith(BUY_PREFIXES) and seen:
            self.turn.bought.append(seen)
        elif button.startswith(SELL_PREFIXES) and seen:
            self.turn.sold.append(seen)
        elif button.startswith(REFRESH_PREFIXES):
            # One click can write up to three refresh blocks (seen: one, the new
            # tavern, then two more). So a refresh is counted when a new
            # tavern shows up after a refresh block (see _note_tavern).
            if not self._refresh_seen:   # the click's first block: gold not yet paid
                self._refresh_gold = opponents.gold_now(self)
            self._refresh_seen = True
        else:
            level = LEVEL_UP.match(button)
            if level:
                self.turn.levelled_to.append(int(level.group(1)))

    def _note_tavern(self):
        """Add the tavern to this turn's list if it has any minion not seen in
        the last one (buying one only shrinks it; a refresh makes new ones).
        Returns True if it added one."""
        shop, spells = tavern_entities(self), tavern_spell_entities(self)
        if not shop and not spells:
            return False
        ids = frozenset(e["id"] for e in shop + spells)
        new = bool(ids - self._tavern_ids)
        if new:
            why = "refresh" if self._refresh_seen else ("turn" if not self.turn.taverns else "other")
            self.steps.shop_shown(shop, spells, self._time, self.turn, why)
            self.turn.taverns.append([Seen(self._name(e), e["card"]) for e in shop])
            self.turn.tavern_spells.append([Seen(self._name(e), e["card"]) for e in spells])
            if self._refresh_seen:
                self.turn.refreshes += 1
                self.turn.refresh_log.append(list(self._refresh_gold))
                self._refresh_seen = False
        self._tavern_ids = ids
        return new

    def _combat_starts(self):
        self._note_tavern()
        self.steps.fight_starts(self._time, self.turn)
        self._refresh_seen = self._tavern_due = False  # nothing new came before the fight
        self._boards_taken = False
        hero = self._hero(self.me)
        if hero is not None:
            self.story.hero = self._name(hero)
        if self._options and not self.story.hero_options:  # names are known by now
            self.story.hero_options = [self._name(e) for e in self._options]
            self.turn.tier = _int(hero["tags"], "PLAYER_TECH_LEVEL", self.turn.tier) or self.turn.tier
        self.turn.combat_number = self.combat_number
        self.turn.lobby = opponents.read_lobby(self)

    def _note_hero_option(self):
        """Before the first fight: the entity being described or changed, if
        it is a hero of yours in your hand, is one you were offered."""
        entity = self.entities.get(self.current) if self.current is not None else None
        if entity is None or any(e is entity for e in self._options):
            return
        tags = entity["tags"]
        if tags.get("CARDTYPE") == "HERO" and tags.get("ZONE") == "HAND" and tags.get("CONTROLLER") == self.me:
            self._options.append(entity)

    def _follow_fight(self, body):
        attack = ATTACK.match(body)
        if attack:
            if not self._boards_taken:
                self._take_boards()
            who = self.entities.get(self._ref(attack.group(1)))
            if who is not None and who["tags"].get("CARDTYPE") == "HERO":
                # The winner's hero hits the loser's: the fight is over.
                won = who["tags"].get("CONTROLLER") == self.me
                self.turn.result = "won" if won else "lost"
                self.turn.damage = _int(who["tags"], "ATK")
                self._pending_attack = None
            elif who is not None:
                self._pending_attack = who
            return
        defender = DEFENDER.search(body)
        if defender and self._pending_attack is not None:
            target = self.entities.get(int(defender.group(1)))
            if target is not None:
                attacker = self._pending_attack
                side = "you" if attacker["tags"].get("CONTROLLER") == self.me else "opponent"
                self.turn.attacks.append((self._on_board(attacker), self._on_board(target), side))
            self._pending_attack = None

    def _take_boards(self):
        """Both boards just before the first attack (or, if nobody attacked, as the fight ended)."""
        self._boards_taken = True
        mine, theirs = [], []
        for e in self._minions_in_play():
            (mine if e["tags"].get("CONTROLLER") == self.me else theirs).append(e)
        order = lambda e: (_int(e["tags"], "ZONE_POSITION"), e["id"])
        self.turn.warband = [self._on_board(e) for e in sorted(mine, key=order)]
        self.turn.opponent_warband = [self._on_board(e) for e in sorted(theirs, key=order)]
        hero = self._hero(self._other_player())
        self.turn.opponent = self._name(hero) if hero is not None else ""
        self.turn.opponent_player = opponents.fight_opponent(hero)

    def _combat_ends(self):
        fight = self.combats[-1] if self.combats else None
        read = fight is not None and (fight.game, fight.number) == (self.games, self.combat_number)
        both_empty = read and not fight.teams_unread and not fight.you.minions and not fight.opponent.minions
        if not self._boards_taken and both_empty:
            self._take_boards()
        if not self.turn.result and (self.turn.attacks or both_empty):
            self.turn.result = "tie"  # nobody's hero attacked
        self.turn = Turn(self.turn.number + 1, tier=self.turn.tier)
        self.story.turns.append(self.turn)

    # --- helpers -----------------------------------------------------------
    def _minions_in_play(self):
        return [e for e in self.entities.values()
                if e["tags"].get("CARDTYPE") == "MINION" and e["tags"].get("ZONE") == "PLAY"
                and _int(e["tags"], "ZONE_POSITION") > 0]

    def _hero(self, controller):
        heroes = self._owned(controller, ("HERO",))
        return heroes[0] if heroes else None

    def _name(self, entity):
        return self.card_names.get(entity["card"]) or entity["card"] or "?"

    def _on_board(self, entity):
        tags = entity["tags"]
        return Minion(self._name(entity), entity["card"], _int(tags, "ATK"),
                      _int(tags, "HEALTH") - _int(tags, "DAMAGE"))


def read_stories(lines):
    """Every Battlegrounds game in these log lines, turn by turn. A last turn
    with nothing in it (the game ended) is dropped."""
    return read_game_file(lines)[0]


def read_game(lines):
    """The StoryReader after one pass over these log lines (empty trailing turns dropped)."""
    reader = StoryReader()
    for line in lines:
        reader.feed(line)
    for story in reader.stories:
        story.turns = trimmed_turns(story)
    return reader


def read_game_file(lines):
    """(stories, combats, card names) from one pass over these log lines: the
    stories as read_stories gives them, the combats as game_log.LogReader finds
    them, and card id -> name as the log showed them."""
    reader = read_game(lines)
    return [s for s in reader.stories if s.turns], reader.combats, reader.card_names


def trimmed_turns(story):
    """The story's turns without the empty ones at the end (the game ended, or the next turn
    has not begun); a new list, the story is not changed."""
    turns = list(story.turns)
    while turns and _empty(turns[-1]):
        turns.pop()
    return turns


def _empty(turn):
    return not (turn.taverns or turn.bought or turn.sold or turn.levelled_to
                or turn.refreshes or turn.attacks or turn.warband or turn.result)


# --- Plain text for one turn (the replay window shows this) ------------------
def _label(card, names):
    """A card's name; one the log left hidden (its id shows) is looked up in
    `names` (card id -> name, e.g. from the card file)."""
    if card.name == card.card_id or card.name == "?":
        return names.get(card.card_id, card.name)
    return card.name


def _board(minions, names):
    return ", ".join(f"{_label(m, names)} {m.attack}/{m.health}" for m in minions) or "(empty)"


def describe_game(story):
    """The game as a whole: hero choice and each turn's one line."""
    chosen = story.hero or "?"
    lines = [story.title(), "", f"Hero: {chosen}"]
    lines.append(f"Offered: {', '.join(story.hero_options)}" if story.hero_options
                 else "Offered: not in the log")
    lines += ["", *[turn_summary(t) for t in story.turns]]
    return lines


def turn_summary(turn):
    """One line for a list of turns."""
    level = f", up to {turn.levelled_to[-1]}" if turn.levelled_to else ""
    fight = f" | {turn.result} vs {turn.opponent}" if turn.result else (
        f" | vs {turn.opponent}" if turn.opponent else "")
    return f"Turn {turn.number}: tier {turn.tier}{level}{fight}"


def describe_turn(turn, names=None):
    """Everything about one turn as plain text lines."""
    names = names or {}
    cards = lambda seen: ", ".join(_label(s, names) for s in seen) or "nothing"
    lines = [turn_summary(turn), ""]
    gold = [g for g, _ in turn.refresh_log]
    paid = f" (gold before each: {', '.join('?' if g is None else str(g) for g in gold)})" if gold else ""
    lines.append(f"Refreshes: {turn.refreshes}{paid}" + (
        f"; levelled up to tier {', '.join(map(str, turn.levelled_to))}" if turn.levelled_to else ""))
    lines.append("Taverns seen:")
    spells = turn.tavern_spells + [[]] * (len(turn.taverns) - len(turn.tavern_spells))
    lines += [f"  {i}. {cards(tavern)}" + (f" | spell: {cards(spell)}" if spell else "")
              for i, (tavern, spell) in enumerate(zip(turn.taverns, spells), 1)] or ["  (none seen)"]
    lines.append(f"Bought: {cards(turn.bought)}")
    lines.append(f"Sold: {cards(turn.sold)}")
    if turn.warband or turn.opponent:
        lines += ["", f"Your warband: {_board(turn.warband, names)}",
                  f"Fought: {turn.opponent or '?'}: {_board(turn.opponent_warband, names)}"]
        if turn.result:
            damage = f", {turn.damage} damage" if turn.result != "tie" else ""
            lines.append(f"Result: you {turn.result}{damage}")
    if turn.attacks:
        lines += ["The fight:", *attack_lines(turn, names)]
    return lines


def attack_lines(turn, names=None):
    """The real attacks of one fight, in order, one plain line each."""
    names = names or {}
    return [f"  {'You' if side == 'you' else 'They'}: {_label(attacker, names)} "
            f"{attacker.attack}/{attacker.health} attacks {_label(defender, names)} "
            f"{defender.attack}/{defender.health}"
            for attacker, defender, side in turn.attacks]
