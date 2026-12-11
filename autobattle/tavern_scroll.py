"""Tavern analysis, part 2: an endless list of simulated shops (no window).

`Feed` makes one shop per refresh, one after another, from the part-1 model in
tavern.py: every refresh puts the old shop back, then draws `slots` copies at
random without replacement from the pool (hidden copies out once, for the whole
run). Nothing is bought or removed between refreshes (not modelled).
Seeded: the same settings and seed give the same rows.

Memory stays flat: rows are kept in chunks of CHUNK and only the newest
MAX_CHUNKS chunks stay; older rows are dropped (row() gives None for them).
The tallies count every row ever made, dropped or not.

The tally compares what the simulator drew with the engine's exact numbers
(tavern.odds_in_rolls / expected_copies). Both come from the simulator's own
rules (docs/TAVERN_RULES.md), not from real games.
"""

import random
from collections import Counter
from dataclasses import dataclass

from . import tavern

CHUNK = 100          # rows per chunk
MAX_CHUNKS = 50      # chunks kept: the newest 5000 rows
BATCH = 50           # rows added each time the window asks for more
LOBBY_SIZE = 5
RANDOM = "random"
TIERS = (1, 2, 3, 4, 5, 6)


@dataclass(frozen=True)
class Settings:
    tier: int = 3
    lobby: tuple = (RANDOM,) * LOBBY_SIZE   # five type names, RANDOM = pick one for me
    duos: bool = False
    hidden: int = 0                         # copies taken by other players (unknown)
    seed: int = 0


@dataclass(frozen=True)
class TallyLine:
    label: str
    rows_hit: int          # refreshes with at least one copy
    rate: float            # rows_hit / refreshes
    exact_rate: float      # the engine's exact chance of at least one in a refresh
    copies_per_row: float  # simulated mean copies per refresh
    exact_copies: float    # the engine's exact mean copies per refresh


def lobby_types_in(cards):
    """Every real minion type in the card list (the all-types marker is not a type)."""
    return sorted({r for c in cards for r in c.races if r not in tavern.NEUTRAL_TYPES})


def resolve_lobby(chosen, all_types, seed):
    """Five distinct types: the chosen ones, then random ones (seeded) for RANDOM or repeated boxes."""
    out = []
    for name in chosen:
        name = name.upper()
        if name != RANDOM.upper() and name in all_types and name not in out:
            out.append(name)
    rng = random.Random(f"lobby{seed}")
    spare = [t for t in all_types if t not in out]
    rng.shuffle(spare)
    while len(out) < LOBBY_SIZE and spare:
        out.append(spare.pop())
    return out[:LOBBY_SIZE]


class Feed:
    """The endless list. `ensure(n)` makes rows up to n; `row(i)` gives shop i (1-based)."""

    def __init__(self, cards, rules, settings):
        self.settings = settings
        self.lobby = resolve_lobby(settings.lobby, lobby_types_in(cards), settings.seed)
        self.pool = tavern.build_pool(cards, rules, settings.tier, self.lobby)
        self.slots = tavern.slots_for(rules, settings.tier)
        self.rng = random.Random(settings.seed)
        flat = [i for i, n in self.pool.copies.items() for _ in range(n)]
        hidden = min(max(0, settings.hidden), len(flat))
        if hidden:
            gone = set(self.rng.sample(range(len(flat)), hidden))
            flat = [c for k, c in enumerate(flat) if k not in gone]
        self.live = flat
        self.hidden = hidden
        self.count = 0
        self._chunks = {}                   # chunk number -> list of rows (tuples of card ids)
        self.card_rows = Counter()          # card id -> refreshes it showed in
        self.card_copies = Counter()        # card id -> copies shown
        self.type_rows = Counter()          # type -> refreshes with a minion of it
        self.type_copies = Counter()
        self._types = {}                    # card id -> lobby types it counts for

    # --- rows -----------------------------------------------------------
    @property
    def first_kept(self):
        """Number of the oldest row still held (1 when nothing was dropped)."""
        return min(self._chunks) * CHUNK + 1 if self._chunks else 1

    def ensure(self, rows):
        """Make rows until `rows` exist (never fewer)."""
        while self.count < rows:
            self._add(self._draw())

    def row(self, number):
        """The shop of refresh `number` (1-based): a tuple of card ids, or None if dropped or not made yet."""
        if number < 1 or number > self.count:
            return None
        chunk = self._chunks.get((number - 1) // CHUNK)
        return None if chunk is None else chunk[(number - 1) % CHUNK]

    def _draw(self):
        if not self.live:
            return ()
        return tuple(self.rng.sample(self.live, min(self.slots, len(self.live))))

    def _add(self, shop):
        number = self.count // CHUNK
        self._chunks.setdefault(number, []).append(shop)
        self.count += 1
        if len(self._chunks) > MAX_CHUNKS:
            del self._chunks[min(self._chunks)]
        seen_types = set()
        for card_id in shop:
            self.card_copies[card_id] += 1
            types = self.types_of(card_id)
            for t in types:
                self.type_copies[t] += 1
            seen_types.update(types)
        for card_id in set(shop):
            self.card_rows[card_id] += 1
        for t in seen_types:
            self.type_rows[t] += 1

    def types_of(self, card_id):
        """The lobby types a minion counts for (an all-types minion counts for every one)."""
        if card_id not in self._types:
            card = self.pool.cards[card_id]
            wild = any(r in tavern.NEUTRAL_TYPES for r in card.races)
            self._types[card_id] = frozenset(t for t in self.lobby if wild or t in card.races)
        return self._types[card_id]

    # --- tally ----------------------------------------------------------
    def tally(self, cards=(), types=()):
        """TallyLine for each watched card id and type (those not in this pool are skipped)."""
        lines = []
        total = self.pool.total
        for card_id in cards:
            if card_id not in self.pool.copies:
                continue
            left = self.pool.copies[card_id]
            lines.append(self._line(self.pool.cards[card_id].name, left, total,
                                    self.card_rows[card_id], self.card_copies[card_id]))
        for t in types:
            if t not in self.lobby:
                continue
            left = self.pool.copies_of(tavern.ids_of_type(self.pool, t))
            lines.append(self._line(f"any {t}", left, total, self.type_rows[t], self.type_copies[t]))
        return lines

    def _line(self, label, left, total, rows_hit, copies):
        n = self.count
        return TallyLine(label, rows_hit, rows_hit / n if n else 0.0,
                         tavern.odds_in_rolls(total, left, self.slots, 1, self.hidden),
                         copies / n if n else 0.0,
                         # hidden copies leave uniformly, so the mean per shop is unchanged
                         tavern.expected_copies(total, left, self.slots))


def rows_in_view(top_px, view_px, row_px, count, margin=1):
    """First and last row number (1-based, inclusive) that a view `view_px` tall, scrolled `top_px`
    down, shows, widened by `margin` rows; empty (1, 0) when there are no rows."""
    if count <= 0:
        return 1, 0
    first = max(1, int(top_px // row_px) + 1 - margin)
    last = min(count, int((top_px + view_px) // row_px) + 1 + margin)
    return first, last


def needs_more(top_px, view_px, row_px, count, ahead=10):
    """True when the view's bottom is within `ahead` rows of the last row made."""
    return (top_px + view_px) / row_px >= count - ahead
