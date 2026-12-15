"""What is on your warband and in the tavern right now, read from a LogReader's
state (its objects, zones and owners). No window: the overlay draws this, and
tests check it on a made-up log.

How the log shows the tavern (checked on all 6 of the owner's logs, 2026-12-10):
during the recruit phase the shop's minions are ZONE=PLAY minions controlled
by the other player (the innkeeper, the one with GameAccountId hi=0). There
were 3, 4, 5 or 6 of them by tavern tier, never more than 6; a refresh
replaces them with new objects; at combat start the opponent's board is made
under that same player, so the tavern is only read outside combat.
The tavern's spell is a BATTLEGROUND_SPELL in play under that player (0 or 1
seen at a time, in a sample of one log's recruit phases, 2026-12-10).
In combat the opponent's minions and hero are in play under that player too.
"""

from dataclasses import dataclass, field

from .game_log import BATTLEGROUNDS


@dataclass(frozen=True)
class Seen:
    """One minion as shown: its name, and its card id (for text and pictures)."""
    name: str
    card_id: str


@dataclass
class BoardNow:
    in_game: bool = False     # a Battlegrounds game has been seen and you are known
    in_combat: bool = False
    warband: list = field(default_factory=list)  # Seen, left to right
    tavern: list = field(default_factory=list)   # Seen, left to right; [] in combat
    spells: list = field(default_factory=list)   # the tavern's spells (Seen); [] in combat
    opponent: list = field(default_factory=list)  # the last opponent's warband as the fight began
    opponent_hero: str = ""                       # that opponent's hero name ("" before any fight)


def _position(entity):
    try:
        return int(entity["tags"].get("ZONE_POSITION", 0)), entity["id"]
    except ValueError:
        return 0, entity["id"]


def _names(reader, entities):
    """Seen minions in board order. A card the log has not named yet shows its id."""
    return [Seen(reader.card_names.get(e["card"]) or e["card"] or "?", e["card"])
            for e in sorted(entities, key=_position)]


def _minions_in_play(reader):
    return [e for e in reader.entities.values()
            if e["tags"].get("CARDTYPE") == "MINION" and e["tags"].get("ZONE") == "PLAY"]


def _bobs(reader, card_type):
    """Cards of this type in play not yours (the innkeeper's, or in combat the opponent's)."""
    return [e for e in reader.entities.values() if e["tags"].get("CARDTYPE") == card_type
            and e["tags"].get("ZONE") == "PLAY" and e["tags"].get("CONTROLLER") != reader.me]


def _name(reader, card_id):
    return reader.card_names.get(card_id) or card_id or "?"


def tavern_entities(reader):
    """The tavern's minions (log objects), left to right: minions in play not
    yours. Only meaningful outside combat (the game replay uses this too)."""
    return sorted((e for e in _minions_in_play(reader) if e["tags"].get("CONTROLLER") != reader.me),
                  key=_position)


def tavern_spell_entities(reader):
    """The tavern's spells (log objects), left to right. Outside combat only."""
    return sorted(_bobs(reader, "BATTLEGROUND_SPELL"), key=_position)


def board_now(reader, previous=None):
    """Your warband, the tavern and the last opponent as they are now.

    In combat the minions in play are the fight's copies (they die and get
    summoned), so your warband shown stays the one from before combat: pass
    the previous result as `previous`. Without it, the copies are shown.
    The opponent is the board the reader took as the newest fight began (the
    same one the odds use): until it takes the new one (both boards are
    built a moment after combat starts), and after the fight, the last one
    stays."""
    if reader.game_type not in BATTLEGROUNDS or reader.me is None:
        return BoardNow()
    previous = previous if previous is not None and previous.in_game else None
    minions = _minions_in_play(reader)
    mine = [e for e in minions if e["tags"].get("CONTROLLER") == reader.me]
    if reader.in_combat:
        warband = list(previous.warband) if previous is not None else _names(reader, mine)
        if reader.combats:  # the newest fight's board, once the reader has taken it
            side = reader.combats[-1].opponent
            opponent = [Seen(_name(reader, m.card_id), m.card_id) for m in side.minions]
            hero = _name(reader, side.hero_card)
        elif previous is not None:
            opponent, hero = previous.opponent, previous.opponent_hero
        else:
            opponent, hero = [], ""
        return BoardNow(True, True, warband, [], [], list(opponent), hero)
    kept = (list(previous.opponent), previous.opponent_hero) if previous is not None else ([], "")
    return BoardNow(True, False, _names(reader, mine), _names(reader, tavern_entities(reader)),
                    _names(reader, tavern_spell_entities(reader)), *kept)
