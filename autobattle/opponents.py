"""The other players: what the log tells about each of them at every fight, and your refreshes'
gold. Reading (from a LogReader's objects) and the plain table rows the Game replay shows; no window.

What the log holds (checked on the 6 inbox logs, 22 games, 2026-12-18; docs/DATA_FORMATS.md "Power.log"):
- Every player has ONE leaderboard hero: the first hero object carrying that player's number
  (PLAYER_ID). The game keeps its tags current all game: HEALTH and DAMAGE (health left = HEALTH -
  DAMAGE), ARMOR, PLAYER_TECH_LEVEL, PLAYER_LEADERBOARD_PLACE, PLAYER_TRIPLES, and HERO_POWER (the hero
  power's card NUMBER, named through the card file). 1512 of 1512 player readings at fight start had
  them (ARMOR is left out when 0). Later hero objects with the same number are fight copies.
- Boards: only of fights you are in (your opponent's, and in Duos the other team's two). Other players'
  fights, shops, buys and gold are not in your log; their damage taken shows only as their health.
- Your gold: RESOURCES - RESOURCES_USED (+ TEMP_RESOURCES) on your player, as it stands when the refresh
  button's block starts (before the refresh is paid); unknown in 69 of 1176 refresh blocks.
"""

from collections import Counter
from dataclasses import dataclass

from .game_log import HERO_NUMBER_TAG, TEAMMATE_TAG, _int

GOLD_TAGS = ("RESOURCES", "RESOURCES_USED", "TEMP_RESOURCES")

LOBBY_HEADINGS = ("Place", "Player", "Hero", "Hero power", "Health", "Armor", "Tier", "Triples",
                  "Last board seen", "Minion types")
REFRESH_HEADINGS = ("Refresh", "Gold before", "Tier")
NOT_IN_LOG = "not in log"


@dataclass(frozen=True)
class Rival:
    """One player as the log showed them when a fight began (you included)."""
    player: int            # the log's player number
    hero: str              # hero card id
    hero_name: str
    hero_power: int = 0    # the hero power's card number (dbfId); 0 = not logged
    health: int = 0        # health left (armor not counted)
    armor: int = 0
    tier: int = 0
    place: int = 0         # leaderboard place, 1 = first
    triples: int = 0
    role: str = ""         # "you", "teammate" (Duos) or ""


def _num(value):
    """A tag's value (or None) as a number; 0 when missing."""
    return _int({"v": value}, "v") if value is not None else 0


def read_lobby(reader):
    """Every player as the reader's log shows them now, ordered by place (unplaced last)."""
    me = _num(reader.me)
    mate = _num(reader.player_tag(reader.me, TEAMMATE_TAG)) if reader.me is not None else 0
    rivals = []
    for number in reader.player_numbers():
        hero = reader.leaderboard_hero(number)
        tags = hero["tags"]
        role = "you" if number == me else "teammate" if number == mate else ""
        rivals.append(Rival(number, hero["card"], reader.card_names.get(hero["card"]) or hero["card"],
                            _int(tags, "HERO_POWER"), _int(tags, "HEALTH") - _int(tags, "DAMAGE"),
                            _int(tags, "ARMOR"), _int(tags, "PLAYER_TECH_LEVEL"),
                            _int(tags, "PLAYER_LEADERBOARD_PLACE"), _int(tags, "PLAYER_TRIPLES"), role))
    return sorted(rivals, key=lambda r: (r.place or 99, r.player))


def gold_now(reader):
    """[gold you have, your tavern tier] right now; gold is None when the log has not said."""
    if reader.me is None:
        return [None, 0]
    have, used, extra = (reader.player_tag(reader.me, tag) for tag in GOLD_TAGS)
    gold = None if have is None else _num(have) - _num(used) + _num(extra)
    hero = reader.leaderboard_hero(reader.me)
    return [gold, _int(hero["tags"], "PLAYER_TECH_LEVEL") if hero else 0]


def fight_opponent(hero):
    """The player number of the hero you are fighting (0 if the object does not carry one)."""
    return _int(hero["tags"], HERO_NUMBER_TAG) if hero is not None else 0


# --- what the Game replay shows ----------------------------------------------------------------------
def power_names(cards):
    """Hero power card number -> name, from the card file (card id -> CardInfo)."""
    return {info.dbf_id: info.name for info in (cards or {}).values() if getattr(info, "dbf_id", 0)}


def _name(card_id, logged, names):
    """The card file's name for a card the log left as its id; else the logged name."""
    return names.get(card_id, logged) if logged in ("", card_id, "?") else logged


def _types(minions, cards):
    counts = Counter()
    for minion in minions:
        info = (cards or {}).get(minion.card_id[:-2] if minion.card_id.endswith("_G") else minion.card_id)
        for race in getattr(info, "races", ()) or ():
            counts["All" if race == "ALL" else race.replace("_", " ").title()] += 1
    return ", ".join(f"{kind} {n}" for kind, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def last_board(turns, index, player):
    """(turn, board) of the latest fight against this player up to turns[index]; (None, []) if never."""
    for turn in reversed(turns[:index + 1]):
        if turn.opponent_player == player and turn.combat_number:
            return turn, turn.opponent_warband
    return None, []


def out_after(turns, player):
    """The turn after whose fight this player had no health left (the first reading at 0 or below
    comes at the next fight), or 0 if never seen out."""
    for previous, turn in zip(turns, turns[1:]):
        rival = next((r for r in turn.lobby if r.player == player), None)
        if rival is not None and rival.health + rival.armor <= 0:
            return previous.number
    return 0


def lobby_rows(turns, index, names=None, cards=None, powers=None):
    """The table rows (LOBBY_HEADINGS) for turns[index]: every player at that fight's start."""
    names, turn = names or {}, turns[index]
    rows = []
    for rival in turn.lobby:
        label = "You" if rival.role == "you" else f"Player {rival.player}" + (
            " (teammate)" if rival.role == "teammate" else "")
        if rival.player == turn.opponent_player and rival.role != "you":
            label += " (fought now)"
        seen_turn, board = last_board(turns, index, rival.player)
        seen = f"turn {seen_turn.number}: " + (", ".join(
            f"{_name(m.card_id, m.name, names)} {m.attack}/{m.health}" for m in board) or "(empty)") \
            if seen_turn else ("(your own)" if rival.role == "you" else "not fought yet")
        out = rival.health + rival.armor <= 0
        gone = out_after(turns[:index + 1], rival.player) if out else 0
        health = (f"out after turn {gone}" if gone else "out") if out else str(rival.health)
        power = (powers or {}).get(rival.hero_power, str(rival.hero_power) if rival.hero_power else "")
        rows.append([str(rival.place or ""), label, _name(rival.hero, rival.hero_name, names), power, health,
                     str(rival.armor), str(rival.tier), str(rival.triples), seen,
                     _types(board, cards) if seen_turn else ""])
    return rows


def lobby_note(turn):
    """One line under the lobby table: why it is empty, or what it shows."""
    if turn.lobby:
        return f"Every player as turn {turn.number}'s fight began. Boards: only from fights against you."
    if not turn.combat_number:
        return "No fight this turn: the players are read when a fight begins."
    return "Not in this saved game (saved before opponents were tracked): use \"Save game records\" on its log."


def refresh_rows(turn):
    """The table rows (REFRESH_HEADINGS): one per refresh, with your gold before it and your tier."""
    rows = [[str(i), NOT_IN_LOG if gold is None else str(gold), str(tier) if tier else NOT_IN_LOG]
            for i, (gold, tier) in enumerate(turn.refresh_log, 1)]
    rows += [[str(i), NOT_IN_LOG, NOT_IN_LOG] for i in range(len(rows) + 1, turn.refreshes + 1)]
    return rows
