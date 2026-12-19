"""Every step of your shop phase, in order, as the log shows it (game record version 3).

Read only; no window. game_story.StoryReader calls `TurnEvents` for every line outside a fight. What it keeps
per turn (docs/DATA_FORMATS.md, "Game record", version 3):
- `events`: one row per action you took, in order: every top-level PLAY, MOVE_MINION or POWER block outside a
  fight (checked on an inbox log, 2026-12-18: a buy, sell, refresh, freeze or level-up is a top-level PLAY block
  of its button with the button's POWER block inside; a card played from hand is a PLAY block of that card; a
  board rearrangement is a MOVE_MINION block). Each row: the line's time, kind, the acting card, where it was,
  its target, the option picked, gold before and after, where the acting card (or the bought / sold one) ended
  up, the cards the step put in your hand or on your board (golden copies, Discover picks, tokens), and your
  board and hand after it. Plus a `shop` row each time a new shop is shown, with each minion's full state.
- `start` / `end`: your board and hand in full (as a fight's minions are kept), gold, and every tag of your
  player and your hero (the game-wide counters: cards played, spells cast, gold spent, ...), at the turn's first
  shop and as the fight begins.
Anything this does not pick out stays in the game's full line stream (game_stream.py), so nothing is lost.
"""

import re
from collections import defaultdict
from dataclasses import asdict

from . import opponents
from .game_log import _int

TOP_BLOCK = re.compile(r"^BLOCK_START BlockType=(PLAY|MOVE_MINION|POWER) Entity=(\[[^\]]*\]|\S+)")
TARGET = re.compile(r" Target=(\[[^\]]*\]|\S+)")
CARD_ID = re.compile(r"cardId=([^\s\]]*)")
SUB_OPTION = re.compile(r" SubOption=(-?\d+)")

# Button cards (prefix of the card id) -> event kind. The spell button comes before the minion one (same prefix).
BUTTONS = (("TB_BaconShop_DragBuy_Spell", "buy_spell"), ("TB_BaconShop_DragBuy", "buy"),
           ("TB_BaconShop_DragSell", "sell"), ("TB_BaconShop_8p_Reroll", "refresh"),
           ("TB_BaconShopTechUp", "level"), ("TB_BaconShopLockAll", "freeze"))
OWN_ZONES = ("PLAY", "HAND")


def kind_of(block, card, entity):
    """The event kind of a top-level block: a shop button, a hero power, a move, else a play."""
    if block == "MOVE_MINION":
        return "move"
    for prefix, kind in BUTTONS:
        if card.startswith(prefix):
            return kind
    if entity is not None and entity["tags"].get("CARDTYPE") == "HERO_POWER":
        return "hero_power"
    return "play" if block == "PLAY" else "power"


class TurnEvents:
    """Follows one reader's shop phase. `reader` is the StoryReader; `turn` dicts live on its Turn objects."""

    def __init__(self, reader):
        self.reader = reader
        self.open = None        # the event whose top-level block has not ended yet
        self._before = set()    # ids of entities that existed when that block started

    # --- called by StoryReader ----------------------------------------------------------------------
    def line(self, body, time, turn):
        if self.open is not None and body.rstrip() == "BLOCK_END":
            self._close(turn)
            return
        top = TOP_BLOCK.match(body)
        if top is None or self.open is not None:
            return
        if not turn.start:
            turn.start = self.snapshot(time)
        reader = self.reader
        acting = reader.entities.get(reader._ref(top.group(2)))
        named = CARD_ID.search(top.group(2))
        card = (acting["card"] if acting else "") or (named.group(1) if named else "")
        target_text = TARGET.search(body)
        target = reader._ref(target_text.group(1)) if target_text else 0
        target_entity = reader.entities.get(target) if isinstance(target, int) else None
        sub = SUB_OPTION.search(body)
        self.open = {
            "t": time, "kind": kind_of(top.group(1), card, acting), "block": top.group(1),
            "card": card, "id": acting["id"] if acting else None,
            "from": self._place(acting),
            "target": [target, target_entity["card"]] if target_entity else None,
            "sub": int(sub.group(1)) if sub else -1,
            "gold": [opponents.gold_now(reader)[0], None],
        }
        self._before = set(reader.entities)
        turn.events.append(self.open)

    def shop_shown(self, shop, spells, time, turn, why):
        """A new shop is up: every minion's and spell's full state, in shop order."""
        if not turn.start:
            turn.start = self.snapshot(time)
        reader = self.reader
        attached = self._attached({e["id"] for e in shop + spells})
        row = lambda e: {"id": e["id"], "pos": _int(e["tags"], "ZONE_POSITION"),
                         "frozen": _int(e["tags"], "FROZEN"), "cost": _int(e["tags"], "COST"),
                         **_minion_dict(reader, e, attached)}
        # The turn's first shop is noted when you first act (game_story), so it goes before that step.
        at = len(turn.events) - (1 if why == "turn" and self.open is not None and turn.events
                                 and turn.events[-1] is self.open else 0)
        turn.events.insert(at, {"t": time, "kind": "shop", "why": why, "minions": [row(e) for e in shop],
                            "spells": [row(e) for e in spells], "gold": [opponents.gold_now(reader)[0]] * 2})

    def snapshot(self, time):
        """Your board and hand in full, gold, and every tag of your player and hero, now."""
        reader = self.reader
        me = reader.me
        board = sorted(reader._owned(me, ("MINION",)), key=lambda e: _int(e["tags"], "ZONE_POSITION"))
        hand = sorted(reader._owned(me, ("MINION", "SPELL", "BATTLEGROUND_SPELL"), ("HAND",)),
                      key=lambda e: _int(e["tags"], "ZONE_POSITION"))
        attached = self._attached({e["id"] for e in board + hand})
        hero = reader.leaderboard_hero(me) if me is not None else None
        player = {**reader.player_init.get(me, {}), **reader.player_tags.get(reader.names.get(me), {})}
        return {"t": time, "gold": opponents.gold_now(reader)[0],
                "board": [{"id": e["id"], **_minion_dict(reader, e, attached)} for e in board],
                "hand": [{"id": e["id"], **_minion_dict(reader, e, attached)} for e in hand],
                "player": dict(sorted(player.items())),
                "hero": dict(sorted(hero["tags"].items())) if hero else {}}

    def fight_starts(self, time, turn):
        if self.open is not None:   # a block the log never ended: closed as it stands
            self._close(turn)
        turn.end = self.snapshot(time)

    # --- helpers --------------------------------------------------------------------------------------
    def _close(self, turn):
        event, reader = self.open, self.reader
        self.open = None
        event["gold"][1] = opponents.gold_now(reader)[0]
        moved = event["target"][0] if event["kind"] in ("buy", "buy_spell", "sell") and event["target"] else event["id"]
        event["to"] = self._place(reader.entities.get(moved))
        event["made"] = [[i, e["card"], *self._place(e)] for i, e in reader.entities.items()
                         if i not in self._before and e["tags"].get("CONTROLLER") == reader.me
                         and e["tags"].get("ZONE") in OWN_ZONES
                         and e["tags"].get("CARDTYPE") not in ("ENCHANTMENT", None)
                         and not e["card"].startswith(tuple(p for p, _ in BUTTONS))]
        mine = lambda zone: [[e["id"], e["card"], _int(e["tags"], "ATK"),
                              _int(e["tags"], "HEALTH") - _int(e["tags"], "DAMAGE")]
                             for e in sorted(reader._owned(reader.me, ("MINION", "SPELL", "BATTLEGROUND_SPELL"),
                                                           (zone,)),
                                             key=lambda e: _int(e["tags"], "ZONE_POSITION"))]
        event["board"], event["hand"] = mine("PLAY"), mine("HAND")

    @staticmethod
    def _place(entity):
        return [entity["tags"].get("ZONE", ""), _int(entity["tags"], "ZONE_POSITION")] if entity else ["", 0]

    def _attached(self, hosts):
        attached = defaultdict(list)
        for e in self.reader.entities.values():
            if e["tags"].get("CARDTYPE") == "ENCHANTMENT" and e["tags"].get("ZONE") == "PLAY":
                host = _int(e["tags"], "ATTACHED", -1)
                if host in hosts:
                    attached[host].append(e)
        return attached


def _minion_dict(reader, entity, attached):
    """A card's full state as a fight's minions are kept (game_log.LoggedMinion), plus golden and type."""
    tags = entity["tags"]
    return {**asdict(reader._minion(entity, attached)), "golden": _int(tags, "PREMIUM"),
            "type": tags.get("CARDTYPE", "")}
