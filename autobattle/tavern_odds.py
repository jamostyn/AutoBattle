"""Tavern analysis, part 3: odds for every minion, and one minion across tiers, turns and refreshes.

No window, no files, standard library only; plain data in (cards, rules), results out.
The exact maths lives in tavern.py (`odds_in_rolls`, `expected_rolls_to_see`, `odds_by_roll`);
this module arranges it: a table of every minion that can appear, one minion by tavern
tier, one minion by turn. The model and its assumptions (pool numbers UNCHECKED, the gold
curve and tier by turn ASSUMED): docs/TAVERN_RULES.md. Simulator's own numbers, not real-game odds.
"""

from dataclasses import dataclass

from .models import DataError
from .tavern import build_pool, expected_rolls_to_see, odds_in_rolls, slots_for


@dataclass(frozen=True)
class OddsRow:
    """One minion's odds in a pool (see `odds_table`)."""
    card_id: str
    name: str
    tier: int
    races: tuple
    copies: int
    one: float          # chance in the next refresh
    within: float       # chance in at least one of the asked-for refreshes
    expected: float     # expected refreshes until first seen (inf = cannot)


def odds_table(pool, slots, hidden=0, rolls=1):
    """An OddsRow for every minion that can appear, best first. Minions with the same
    copy count share one calculation."""
    by_copies = {}
    rows = []
    for card_id, left in pool.copies.items():
        if left not in by_copies:
            by_copies[left] = (odds_in_rolls(pool.total, left, slots, 1, hidden),
                               odds_in_rolls(pool.total, left, slots, rolls, hidden),
                               expected_rolls_to_see(pool.total, left, slots, hidden))
        card = pool.cards[card_id]
        rows.append(OddsRow(card_id, card.name, card.tier, card.races, left, *by_copies[left]))
    return sorted(rows, key=lambda r: (-r.one, r.name))


ROW_FIELDS = {"name": lambda r: r.name.lower(), "tier": lambda r: r.tier,
              "types": lambda r: ", ".join(r.races).lower(), "copies": lambda r: r.copies,
              "one": lambda r: r.one, "within": lambda r: r.within, "expected": lambda r: r.expected}


def filter_rows(rows, text):
    """Rows whose name, id, type or tier ("t3" or "3") contains every word of `text` (ignoring case)."""
    words = text.lower().split()
    def hit(r):
        hay = f"{r.name} {r.card_id} {' '.join(r.races)} t{r.tier} {r.tier}".lower()
        return all(w in hay for w in words)
    return [r for r in rows if hit(r)]


def sort_rows(rows, field, descending=False):
    """Rows sorted by a column (a key of ROW_FIELDS); ties keep the name order."""
    ordered = sorted(rows, key=lambda r: r.name.lower())
    return sorted(ordered, key=ROW_FIELDS[field], reverse=descending)


# --- one minion across tiers and turns ------------------------------------
@dataclass(frozen=True)
class TierOdds:
    tier: int
    can_appear: bool
    slots: int = 0
    copies: int = 0
    pool_total: int = 0
    one: float = 0.0
    within: float = 0.0
    expected: float = float("inf")


def odds_by_tier(cards, rules, card_id, lobby_types, hidden=0, rolls=1, removed=None):
    """TierOdds for tavern tiers 1..6 for one minion (id): `can_appear` is False below its own tier."""
    out = []
    for tier in sorted(int(t) for t in rules["shop_size"]):
        pool = build_pool(cards, rules, tier, lobby_types, removed)
        left = pool.copies.get(card_id, 0)
        if not left:
            out.append(TierOdds(tier, False))
            continue
        slots = slots_for(rules, tier)
        out.append(TierOdds(tier, True, slots, left, pool.total,
                            odds_in_rolls(pool.total, left, slots, 1, hidden),
                            odds_in_rolls(pool.total, left, slots, rolls, hidden),
                            expected_rolls_to_see(pool.total, left, slots, hidden)))
    return out


def parse_numbers(text, label="the list"):
    """'3, 4,5' -> [3, 4, 5]; blank -> []. DataError for anything else."""
    try:
        return [int(p) for p in (text or "").replace(";", ",").split(",") if p.strip()]
    except ValueError:
        raise DataError(f"{label} must be whole numbers separated by commas, got {text!r}.") from None


def _at_turn(values, turn):
    """The value for turn 1.. from a list whose last value repeats."""
    return values[min(turn, len(values)) - 1]


def gold_for_turn(rules, turn):
    """Gold at the start of a turn from the rules' gold curve (start, +per_turn, max)."""
    try:
        g = rules["gold"]
        return min(int(g["max"]), int(g["start"]) + int(g["per_turn"]) * (turn - 1))
    except (KeyError, TypeError, ValueError):
        raise DataError("The tavern rules have no gold curve (gold: start, per_turn, max).") from None


@dataclass(frozen=True)
class TurnOdds:
    turn: int
    gold: int
    refresh_gold: int
    refreshes: int         # shops seen this turn: the free one plus the paid refreshes
    tier: int
    can_appear: bool
    this_turn: float       # chance it shows at least once this turn
    by_end: float          # chance it has shown at least once from turn 1 to the end of this turn


def odds_by_turn(cards, rules, card_id, lobby_types, turns, tiers=None, refresh_gold=None, hidden=0):
    """TurnOdds for turns 1..turns.

    Assumptions (docs/TAVERN_RULES.md section 8): `tiers` = tavern tier by turn (default: the rules'
    `assumed_tier_by_turn`; the last value repeats); gold by turn from the rules' gold curve;
    `refresh_gold` = gold spent on refreshes each turn (default: ALL of the turn's gold; the last value
    repeats; capped at the turn's gold); a refresh costs `refresh_cost`; each turn also has the free shop.
    Within a turn the hidden copies stay out (exact mixture); turns are treated as independent."""
    tiers = tiers or [int(t) for t in rules.get("assumed_tier_by_turn", [])]
    if not tiers:
        raise DataError("No tavern tier by turn: pass tiers or add assumed_tier_by_turn to the rules.")
    cost = max(1, int(rules.get("refresh_cost", 1)))
    miss_so_far, out = 1.0, []
    for turn in range(1, max(0, turns) + 1):
        gold = gold_for_turn(rules, turn)
        spend = gold if not refresh_gold else max(0, min(gold, _at_turn(refresh_gold, turn)))
        shops = 1 + spend // cost
        tier = max(1, min(max(int(t) for t in rules["shop_size"]), _at_turn(tiers, turn)))
        pool = build_pool(cards, rules, tier, lobby_types)
        left = pool.copies.get(card_id, 0)
        chance = odds_in_rolls(pool.total, left, slots_for(rules, tier), shops, hidden) if left else 0.0
        miss_so_far *= 1 - chance
        out.append(TurnOdds(turn, gold, spend, shops, tier, bool(left), chance, 1 - miss_so_far))
    return out


# --- what the window shows (text made here so it can be tested without a window) ---------
@dataclass(frozen=True)
class OddsContext:
    """The settings the Odds page works from: the cards allowed (Duos-only already in or out),
    the rules, the tavern tier, the lobby's types and the copies taken by others."""
    cards: list
    rules: dict
    tier: int
    lobby: list
    hidden: int = 0


def pct(x):
    return f"{x:.1%}"


def expected_text(x):
    return "never" if x == float("inf") else f"{x:.1f}"


def row_values(r):
    """Strings for one table row: name, tier, types, copies, next refresh, within N, expected refreshes."""
    return (r.name, r.tier, ", ".join(r.races) or "none", r.copies, pct(r.one), pct(r.within), expected_text(r.expected))


def tier_values(t):
    if not t.can_appear:
        return (t.tier, "-", "-", "can't appear", "-", "-")
    return (t.tier, t.copies, t.slots, pct(t.one), pct(t.within), expected_text(t.expected))


def turn_values(t):
    if not t.can_appear:
        return (t.turn, t.gold, t.refresh_gold, t.refreshes, t.tier, "can't appear yet", "-")
    return (t.turn, t.gold, t.refresh_gold, t.refreshes, t.tier, pct(t.this_turn), pct(t.by_end))


def gold_curve_text(rules):
    """The gold curve in words, from the rules (never typed twice)."""
    first, second, last = (gold_for_turn(rules, t) for t in (1, 2, 10 ** 6))
    return f"gold {first} on turn 1, +{second - first} a turn, up to {last}"
