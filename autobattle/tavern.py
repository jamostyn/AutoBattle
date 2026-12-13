"""Tavern analysis, part 1: how likely each minion is to show in the shop.

No window, no files except the optional readers below, standard library only.
Patch-dependent numbers (copies per tier, shop size per tier, lobby type count,
refresh cost) are NOT here: they come from a rules dict, loaded from the
private `data/tavern_rules.json` (`load_rules`); the minion list comes from the
private card file (`load_pool_cards`). Tests pass made-up rules and cards.
Every rule and its source / checked state: docs/TAVERN_RULES.md.

Model (the simulator's own, each line is an assumption stated in
docs/TAVERN_RULES.md):
- The shared pool holds `copies[tier]` copies of every minion of the lobby.
- A shop of `slots` minions is `slots` copies drawn at random, without
  replacement, from the copies that are left (every copy equally likely).
- A refresh puts the old shop back, then draws a new one (no buying between
  refreshes; known removals can be passed in).
- Copies held by other players (their boards and hands) are unknown: `hidden`
  copies are taken out of the pool uniformly at random, and the same hidden set
  stays out for every refresh you ask about.

Maths:
- One refresh, a target of `c` copies in a pool of `N`, `n` slots: exact
  hypergeometric, P(at least one) = 1 - C(N-c, n) / C(N, n).
- Several refreshes with nothing hidden: independent shops, 1 - (1-p)^R, exact.
- Several refreshes with `hidden` copies out: exact mixture over how many of
  the target's copies the hidden set took (hypergeometric weights).
- Part 3 (the table of every minion, one minion by tier / turn / refresh number) is in
  tavern_odds.py; `expected_rolls_to_see` and `odds_by_roll` here are its exact pieces.
- `simulate` is the Monte Carlo version of the same model (seeded), used as a
  cross-check and for anything the formulas do not cover.
"""

import argparse
import json
import random
import sys
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from math import comb
from pathlib import Path

from .card_file import DEFAULT_PATH as CARD_FILE
from .models import DataError
from .card_data_files import RULES
from .paths import card_data_file

RULES_FILE = card_data_file(RULES.place)
NEUTRAL_TYPES = ("ALL",)      # a minion of every type: in any lobby


@dataclass(frozen=True)
class PoolCard:
    """One minion kind as the pool sees it."""
    card_id: str
    name: str
    tier: int
    races: tuple = ()          # () = neutral
    duos_only: bool = False
    attack: int = 0            # for display only (the scrolling tavern)
    health: int = 0


@dataclass
class Pool:
    """Copies left in the shared pool, by card id, for one tavern tier and lobby."""
    cards: dict                # card id -> PoolCard
    copies: dict               # card id -> copies left (only cards with copies > 0)

    @property
    def total(self):
        return sum(self.copies.values())

    def copies_of(self, card_ids):
        return sum(self.copies.get(i, 0) for i in card_ids)


# --- rules and data -------------------------------------------------------
def load_rules(path=RULES_FILE):
    """The patch's numbers (a dict). DataError when the file is missing or incomplete."""
    path = Path(path)
    try:
        rules = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise DataError(f"Could not read the tavern rules {path}: {err}") from err
    missing = [k for k in ("copies", "shop_size") if not isinstance(rules.get(k), dict)]
    if not missing:
        missing = [f"{k} for tier {t}" for k in ("copies", "shop_size")
                   for t in range(1, 7) if str(t) not in rules[k]]
    if missing:
        raise DataError(f"Tavern rules {path} lack: {', '.join(missing)}")
    return rules


def load_pool_cards(path=CARD_FILE, duos=False):
    """PoolCards from the private card file: the base (non-golden) minions the card file
    marks as Battlegrounds pool minions. Duos-only minions only when `duos`."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise DataError(f"Could not read the card file {path}: {err}") from err
    out = []
    for c in raw:
        if c.get("type") != "MINION" or not c.get("isBattlegroundsPoolMinion"):
            continue
        only = bool(c.get("isBattlegroundsDuosExclusive"))
        if only and not duos:
            continue
        out.append(PoolCard(c["id"], c.get("name", c["id"]), int(c.get("techLevel", 0)),
                            tuple(c.get("races") or ([c["race"]] if c.get("race") else [])), only,
                            int(c.get("attack", 0)), int(c.get("health", 0))))
    return out


def lobby_allows(card, lobby_types):
    """Neutral and all-type minions always; a typed minion when ANY of its types is in the lobby."""
    if not card.races or any(r in NEUTRAL_TYPES for r in card.races):
        return True
    return any(r in lobby_types for r in card.races)


def build_pool(cards, rules, tier, lobby_types=None, removed=None):
    """The pool you can draw from at this tavern tier.

    lobby_types: the lobby's minion types (None = every type, unchecked lobby).
    removed: card id -> copies known to be out of the pool (yours, what you saw);
    a golden id ("..._G") counts 3 copies of the normal card."""
    types = None if lobby_types is None else {t.upper() for t in lobby_types}
    gone = Counter()
    for card_id, n in (removed or {}).items():
        base, per = (card_id[:-2], 3) if card_id.endswith("_G") else (card_id, 1)
        gone[base] += n * per
    cards_by_id, copies = {}, {}
    for card in cards:
        if card.tier < 1 or card.tier > tier or (types is not None and not lobby_allows(card, types)):
            continue
        base_copies = (rules.get("copies") or {}).get(str(card.tier))
        if base_copies is None:
            raise DataError(f"The tavern rules give no copy count for tier {card.tier}")
        cards_by_id[card.card_id] = card
        left = max(0, int(base_copies) - gone.get(card.card_id, 0))
        if left:
            copies[card.card_id] = left
    return Pool(cards_by_id, copies)


def slots_for(rules, tier):
    """Minions a shop shows at this tavern tier."""
    try:
        return int(rules["shop_size"][str(tier)])
    except KeyError:
        raise DataError(f"The tavern rules give no shop size for tier {tier}") from None


# --- exact maths ----------------------------------------------------------
def p_at_least_one(total, target, slots):
    """P(at least one of `target` copies is in a shop of `slots` drawn from `total` copies)."""
    slots = min(slots, total)
    if target <= 0 or slots <= 0:
        return 0.0
    return float(1 - Fraction(comb(total - target, slots), comb(total, slots)))


def expected_copies(total, target, slots):
    """Mean number of the target's copies in one shop."""
    return min(slots, total) * target / total if total else 0.0


def _hidden_mixture(total, target, hidden):
    """[(weight, target copies left, pool left)] over how many of the target the hidden copies took."""
    hidden = min(max(0, hidden), total)
    out = []
    denominator = comb(total, hidden)
    for taken in range(max(0, hidden - (total - target)), min(target, hidden) + 1):
        weight = Fraction(comb(target, taken) * comb(total - target, hidden - taken), denominator)
        out.append((weight, target - taken, total - hidden))
    return out


def _miss_one(left, pool, slots):
    """Exact chance a shop of `slots` drawn from `pool` copies holds none of the `left` target copies."""
    n = min(slots, pool)
    if left <= 0 or pool <= 0 or n <= 0:
        return Fraction(1)
    return Fraction(comb(pool - left, n), comb(pool, n))


def odds_in_rolls(total, target, slots, rolls=1, hidden=0):
    """P(at least one target copy in at least one of `rolls` refreshes), exact.
    `hidden` copies are out of the pool, chosen uniformly at random once and kept for all rolls."""
    if rolls <= 0:
        return 0.0
    miss = sum(weight * _miss_one(left, pool, slots) ** rolls
               for weight, left, pool in _hidden_mixture(total, target, hidden))
    return float(1 - miss)


def expected_rolls_to_see(total, target, slots, hidden=0):
    """Expected number of refreshes until the target first shows (the next refresh is number 1), exact.
    Nothing hidden: 1 / p. With hidden copies: the weighted mean over the hidden mixture;
    infinity when the hidden copies can take every copy of the target."""
    mean = Fraction(0)
    for weight, left, pool in _hidden_mixture(total, target, hidden):
        miss = _miss_one(left, pool, slots)
        if miss == 1:
            return float("inf")
        mean += weight / (1 - miss)
    return float(mean)


def odds_by_roll(total, target, slots, rolls, hidden=0):
    """[chance the target has shown at least once by refresh k] for k = 1..rolls, exact."""
    mixture = [(weight, _miss_one(left, pool, slots))
               for weight, left, pool in _hidden_mixture(total, target, hidden)]
    return [float(1 - sum(w * m ** k for w, m in mixture)) for k in range(1, max(0, rolls) + 1)]


def ids_of_type(pool, race):
    """Card ids in the pool that have this type (an all-type minion counts for every type)."""
    race = race.upper()
    return [i for i, c in pool.cards.items() if i in pool.copies and (race in c.races
            or any(r in NEUTRAL_TYPES for r in c.races))]


def ids_of_tier(pool, tier):
    return [i for i, c in pool.cards.items() if i in pool.copies and c.tier == tier]


def find_cards(pool, text):
    """Pool card ids whose id or name equals `text` (ignoring case)."""
    low = text.lower()
    return [i for i, c in pool.cards.items() if i.lower() == low or c.name.lower() == low]


# --- Monte Carlo ----------------------------------------------------------
@dataclass
class SimResult:
    runs: int
    seed: int
    first: float               # chance in one refresh
    at_least_one: float        # chance in at least one of `rolls` refreshes
    mean_copies: float         # mean copies of the target per refresh


def simulate(pool, slots, target_ids, rolls=1, hidden=0, runs=10000, seed=0):
    """The same model played out `runs` times (seeded): hidden copies out once per run,
    then `rolls` fresh shops."""
    rng = random.Random(seed)
    targets = set(target_ids)
    flat = [i for i, n in pool.copies.items() for _ in range(n)]
    hidden = min(max(0, hidden), len(flat))
    first = any_hit = copies_seen = 0
    for _ in range(runs):
        live = flat if not hidden else _without(flat, hidden, rng)
        hit = False
        for roll in range(max(1, rolls)):
            shop = rng.sample(live, min(slots, len(live)))
            n = sum(1 for i in shop if i in targets)
            if roll == 0:
                first += n > 0
                copies_seen += n
            hit = hit or n > 0
        any_hit += hit
    return SimResult(runs, seed, first / runs, any_hit / runs, copies_seen / runs)


def _without(flat, hidden, rng):
    drop = set(rng.sample(range(len(flat)), hidden))
    return [c for k, c in enumerate(flat) if k not in drop]


# --- command line ---------------------------------------------------------
def _parse_removed(text):
    out = Counter()
    for part in filter(None, (p.strip() for p in (text or "").split(","))):
        name, _, n = part.partition(":")
        out[name.strip()] += int(n) if n else 1
    return out


def build_parser():
    p = argparse.ArgumentParser(prog="python3 -m autobattle.tavern",
                                description="Shop odds from the simulator's own model (not real-game odds).")
    p.add_argument("--tier", type=int, help="your tavern tier (not needed with --by-turn or --by-tier)")
    p.add_argument("--types", help="the lobby's minion types, comma separated (default: all)")
    p.add_argument("--card", help="a card id or name: its chance to show")
    p.add_argument("--type", dest="type_", help="a minion type: chance of any minion of it")
    p.add_argument("--rolls", type=int, default=1, help="refreshes (default 1)")
    p.add_argument("--gold", type=int, help="your gold: refreshes = gold // refresh cost (overrides --rolls)")
    p.add_argument("--removed", help="known copies out of the pool: id:count,id:count (a _G id counts 3)")
    p.add_argument("--hidden", type=int, default=0, help="unknown copies held by other players (random)")
    p.add_argument("--slots", type=int, help="shop size (default: the rules for your tier)")
    p.add_argument("--top", type=int, default=0, help="also list the N most likely cards")
    p.add_argument("--duos", action="store_true", help="include Duos-only minions")
    p.add_argument("--all", action="store_true", help="table of EVERY minion that can appear (needs --tier)")
    p.add_argument("--by-tier", action="store_true", help="--card's odds at tavern tiers 1-6")
    p.add_argument("--by-turn", action="store_true",
                   help="--card's odds turn by turn (gold curve from the rules, free shop + refreshes)")
    p.add_argument("--turns", type=int, default=10, help="turns for --by-turn (default 10)")
    p.add_argument("--tiers", help="--by-turn: tavern tier per turn, comma separated, last repeats (default: the rules')")
    p.add_argument("--refresh-gold", help="--by-turn: gold spent on refreshes per turn, comma separated, last repeats "
                                          "(default: all of the turn's gold)")
    p.add_argument("--mc", type=int, default=0, metavar="RUNS", help="also run a Monte Carlo check")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--rules", default=str(RULES_FILE))
    p.add_argument("--cards", default=str(CARD_FILE))
    return p


def _inf(x, fmt="{:.1f}"):
    return "never" if x == float("inf") else fmt.format(x)


def _run_time_tables(args, rules, cards, lobby, out):
    """--by-tier and --by-turn: one minion's odds across tiers / turns."""
    from . import tavern_odds     # here, not at the top: tavern_odds imports this module
    matches = [c for c in cards if args.card and args.card.lower() in (c.card_id.lower(), c.name.lower())]
    if not matches:
        raise DataError("--by-tier and --by-turn need --card with a minion's exact name or id.")
    card, rolls = matches[0], args.rolls
    out(f"{card.name} (tier {card.tier}); lobby: {', '.join(lobby) if lobby else 'all types, unchecked'}; "
        f"{args.hidden} unknown copies held by others. Simulator's own numbers (docs/TAVERN_RULES.md).")
    if args.by_tier:
        out(f"By tavern tier (shop of that tier; 'within' = at least once in {rolls} refreshes):")
        for t in tavern_odds.odds_by_tier(cards, rules, card.card_id, lobby, args.hidden, rolls):
            out(f"  tier {t.tier}: " + (f"{t.copies} of {t.pool_total} copies, {t.slots} per shop, next refresh {t.one:.1%}, "
                f"within {rolls} {t.within:.1%}, expected refreshes {_inf(t.expected)}" if t.can_appear else "cannot appear"))
    if args.by_turn:
        tiers = tavern_odds.parse_numbers(args.tiers, "--tiers")
        spend = tavern_odds.parse_numbers(args.refresh_gold, "--refresh-gold")
        g = rules.get("gold", {})
        out(f"By turn. ASSUMED: gold {g.get('start')} on turn 1, +{g.get('per_turn')} a turn, max {g.get('max')}; "
            f"tier by turn {tiers or rules.get('assumed_tier_by_turn')}; gold on refreshes "
            f"{spend or 'all of the turn' + chr(39) + 's gold'}; the free shop each turn counts.")
        for t in tavern_odds.odds_by_turn(cards, rules, card.card_id, lobby, args.turns, tiers, spend, args.hidden):
            out(f"  turn {t.turn}: tier {t.tier}, gold {t.gold}, {t.refreshes} shops, "
                + (f"this turn {t.this_turn:.1%}, by the end of it {t.by_end:.1%}" if t.can_appear
                   else "cannot appear yet"))


def run(args, out=print):
    from . import tavern_odds     # here, not at the top: tavern_odds imports this module
    rules = load_rules(args.rules)
    cards = load_pool_cards(args.cards, args.duos)
    lobby = [t.strip() for t in args.types.split(",")] if args.types else None
    if args.by_tier or args.by_turn:
        _run_time_tables(args, rules, cards, lobby, out)
        return 0
    if args.tier is None:
        raise DataError("--tier is needed (except with --by-turn or --by-tier).")
    pool = build_pool(cards, rules, args.tier, lobby, _parse_removed(args.removed))
    slots = args.slots or slots_for(rules, args.tier)
    rolls = args.gold // int(rules.get("refresh_cost", 1)) if args.gold is not None else args.rolls
    out(f"Tier {args.tier}: {len(pool.copies)} minions, {pool.total} copies in the pool, "
        f"{slots} per shop, {rolls} refresh(es), {args.hidden} unknown copies held by others "
        f"(lobby: {', '.join(lobby) if lobby else 'all types, unchecked'})")
    out("Simulator's own numbers (model in docs/TAVERN_RULES.md), not odds seen in real games.")
    targets = []
    if args.card:
        ids = find_cards(pool, args.card)
        if not ids:
            raise DataError(f"'{args.card}' is not in this pool (wrong tier or type, or all copies out)")
        targets.append((f"card {pool.cards[ids[0]].name}", ids))
    if args.type_:
        targets.append((f"any {args.type_.upper()} minion", ids_of_type(pool, args.type_)))
    for label, ids in targets:
        c = pool.copies_of(ids)
        out(f"{label}: {c} copies left of {pool.total}; "
            f"one refresh {odds_in_rolls(pool.total, c, slots, 1, args.hidden):.1%}, "
            f"at least once in {rolls}: {odds_in_rolls(pool.total, c, slots, rolls, args.hidden):.1%}, "
            f"expected per refresh {expected_copies(pool.total, c, slots):.2f} (exact)")
        if args.mc:
            r = simulate(pool, slots, ids, rolls, args.hidden, args.mc, args.seed)
            out(f"   Monte Carlo {r.runs} runs, seed {r.seed}: one refresh {r.first:.1%}, "
                f"at least once in {rolls}: {r.at_least_one:.1%}")
    if args.all:
        out(f"Every minion that can appear (copies, next refresh, at least once in {rolls}, expected refreshes to first sight):")
        for r in tavern_odds.odds_table(pool, slots, args.hidden, rolls):
            out(f"  {r.name} (T{r.tier}, {'/'.join(r.races) or 'neutral'}) x{r.copies}: {r.one:.1%} / "
                f"{r.within:.1%} / {_inf(r.expected)}")
    if args.top:
        out(f"Most likely cards (one refresh / at least once in {rolls}):")
        for r in tavern_odds.odds_table(pool, slots, args.hidden, rolls)[:args.top]:
            out(f"  {r.name} ({r.card_id}) x{r.copies}: {r.one:.1%} / {r.within:.1%}")
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except DataError as err:
        print(err, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
