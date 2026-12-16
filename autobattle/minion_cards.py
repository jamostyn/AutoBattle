"""The Minions tab's card view, without a window: the size of the tiles and their grid, the tier rows,
which tiles a scroll position shows, what one card says (and what Copy gives), and what the keys do.

One tile's drawing is `card_face.py`; `gui/minion_cards_view.py` only draws these numbers and shapes, and
the picture tool (`tools/card_view_mockup.py`) draws the same ones offline. Sizes are in pixels. Nothing
here imports tkinter.

The grid: each tile is the whole card picture (the card in the saved file, frame included, at its own size; shrunk
by a whole-factor fraction only when the view is shorter than one tile) with the details beside it. The
details column takes the spare width (within limits); every row has the same height (a band above the
tiles, where a tier's first row says its tier). Each tier starts a new row. Scrolling is by pixels
(gui/finger_scroll.py).
"""

import re
from dataclasses import dataclass, replace

from . import vocabulary as V
from .card_art import CARD_SIZE, scale_fraction
from .card_face import PAD, TEXT_GAP, Shape
from .card_file import plain_text
from .models import describe_effect

GAP = 10                       # pixels between tiles, and under each row
BAND = 24                      # pixels above each row of tiles: the tier's name on its first row
EDGE = 8                       # pixels kept free at the left and right of the grid
TEXT_MIN, TEXT_MAX = 170, 270  # width of the details column beside the picture
MIN_VIEW_H = 200               # the view's least height (the picture is shrunk to fit it)
HEADER_INK, HEADER_LINE = "#3c4048", "#c9ccd2"


# --- which minions are listed ------------------------------------------------------
def listed(library, search="", tier=None, kind=None, golden=False, copies=False):
    """The library's minions the Minions tab lists, by tier then name: golden catalog cards only with
    `golden`, older sets' copies only with `copies` (your own minions always), then the search text (in the
    name), the tier and the type."""
    text = search.strip().lower()
    found = sorted(library.minions.values(), key=lambda m: (m.tier, m.name.lower()))
    if not golden:
        found = [m for m in found if m.name not in library.catalog_golden]
    if not copies:
        found = [m for m in found if m.name not in library.catalog_copies]
    if text:
        found = [m for m in found if text in m.name.lower()]
    if tier is not None:
        found = [m for m in found if m.tier == tier]
    if kind is not None:
        found = [m for m in found if kind in m.types]
    return found


# --- what a card says ----------------------------------------------------------
@dataclass
class Face:
    name: str
    tier: int
    attack: int
    health: int
    types: str
    text: str
    golden: bool = False
    note: str = ""             # small print under the card: the card id when two cards share a name, "Your minion"


YOUR_MINION = "Your minion"


def card_text(raw):
    """A card file's rules text as plain words (no markup, no placeholder marks). Its line breaks stay
    (keywords on their own lines, as on the card), except in "[x]" text, whose breaks only set the game's
    own line lengths."""
    raw = raw.replace("&nbsp;", " ").replace("$", "").replace("#", "")
    if not raw.lstrip().startswith("[x]"):
        return "\n".join(filter(None, (plain_text(part) for part in raw.split("\n"))))
    lines, run = [], []
    for part in raw.split("\n"):   # [x]: lines join up, but a line that is only a bold keyword stays alone
        if re.fullmatch(r"\s*(\[x\])?\s*<b>[^<]*</b>\s*", part):
            lines += [" ".join(run), part] if run else [part]
            run = []
        else:
            run.append(part)
    lines.append(" ".join(run))
    return "\n".join(filter(None, (plain_text(line) for line in lines)))


def without_needless_notes(faces):
    """The faces with the card-id note kept only where two listed cards show the same name (the id then
    tells them apart); "Your minion" always stays."""
    names = {}
    for card in faces:
        names[card.name] = names.get(card.name, 0) + 1
    return [card if card.note == YOUR_MINION or names[card.name] > 1 else replace(card, note="") for card in faces]


def face(minion, info=None):
    """What the card shows for a library minion; `info` = its card in the card file, if it has one.
    Without card text (your own minions, or a plain card) the effects are written out in words. Keywords
    the text does not already say are put in front of it once (never a second time)."""
    golden = minion.name.endswith(V.GOLDEN_SUFFIX) or bool(info is not None and info.golden)
    if info is not None:
        name = info.name
        rest = minion.name[len(info.name):] if minion.name.startswith(info.name) else ""
        note = rest.replace(V.GOLDEN_SUFFIX, "").strip().strip("()").strip()
    else:
        name, note = minion.name, YOUR_MINION
        if golden:
            name = name[:-len(V.GOLDEN_SUFFIX)]
    text = card_text(info.text) if info is not None else ""
    if not text:
        text = "; ".join(describe_effect(e) for e in minion.effects)
    said = text.lower()
    missing = [V.display(k) for k in minion.keywords if V.display(k).lower() not in said]
    if missing:
        text = "\n".join([" ".join(f"{k}." for k in missing)] + ([text] if text else []))
    types = "All" if info is not None and "ALL" in info.races else ", ".join(minion.types)
    return Face(name, minion.tier, minion.attack, minion.health, types, text, golden, note)


def copy_text(card):
    """What Copy gives for a card (a Face): everything it shows, the full text never cut."""
    lines = [card.name + (" (golden)" if card.golden else ""),
             " · ".join(filter(None, [f"Tier {card.tier}", card.types])),
             f"{card.attack} attack, {card.health} health"]
    if card.text:
        lines.append(card.text)
    if card.note:
        lines.append(card.note)
    return "\n".join(lines)


def header_text(tier, count):
    return f"Tier {tier}  ·  {count} minion{'s' if count != 1 else ''}"


# --- the grid ----------------------------------------------------------------
@dataclass
class Grid:
    """Where every tile goes. rows: (tier, [card indices]) top to bottom; `starts`: rows that begin a tier;
    picture: (width, height, zoom, shrink) of the card picture on every tile."""
    cols: int
    card_w: int
    card_h: int
    left: int
    rows: list
    starts: dict               # row number -> (tier, cards in that tier)
    view_h: int
    where: dict                # card index -> (row, column)
    picture: tuple
    hgap: int = GAP

    @property
    def row_h(self):
        return BAND + self.card_h + GAP

    @property
    def cell_w(self):
        return self.card_w + self.hgap

    def total_height(self):
        """The scrolled area's height."""
        return len(self.rows) * self.row_h

    def place(self, index):
        """(row, column) of card `index`, or None."""
        return self.where.get(index)

    def origin(self, index):
        """Top left (x, y) of card `index` in the scrolled area."""
        row, column = self.place(index)
        return self.left + column * self.cell_w, row * self.row_h + BAND

    def index_at(self, x, y):
        """The card under a point of the scrolled area, or None (gap, band, past the last card, outside)."""
        if x < self.left or y < 0:
            return None
        row, inside = int(y // self.row_h), y % self.row_h
        column = int((x - self.left) // self.cell_w)
        if row >= len(self.rows) or inside < BAND or inside >= BAND + self.card_h:
            return None
        if column >= self.cols or (x - self.left) % self.cell_w >= self.card_w:
            return None
        members = self.rows[row][1]
        return members[column] if column < len(members) else None

    def visible_rows(self, top, height):
        """(first, last) row numbers (inclusive) a view `height` tall scrolled `top` down shows, plus one
        either side; (0, -1) when there are no rows."""
        if not self.rows:
            return 0, -1
        first = max(0, int(top // self.row_h) - 1)
        return first, min(len(self.rows) - 1, int((top + height) // self.row_h) + 1)

    def top_to_show(self, index, top, height):
        """The scroll position that has card `index`'s tile (with its tier band) fully in view, moving as
        little as possible."""
        start = self.place(index)[0] * self.row_h
        if start < top:
            return start
        if start + self.row_h - GAP > top + height:
            return max(0, min(start, start + self.row_h - GAP - height))
        return top

    def move(self, index, key, rows_in_view):
        """Where an arrow/Home/End/Page key takes the selection (None = nothing was selected: the first card).
        Up and Down keep the column, in the row above or below (a shorter row: its last card)."""
        count = sum(len(members) for _, members in self.rows)
        if count <= 0:
            return None
        if index is None:
            return 0
        if key == "Home":
            return 0
        if key == "End":
            return count - 1
        if key in ("Left", "Right"):
            return min(count - 1, max(0, index + (1 if key == "Right" else -1)))
        step = {"Up": -1, "Down": 1, "Prior": -rows_in_view, "Next": rows_in_view}.get(key)
        if step is None:
            return index
        row, column = self.place(index)
        target = self.rows[min(len(self.rows) - 1, max(0, row + step))][1]
        return target[min(column, len(target) - 1)]

    def band_shapes(self, row, width):
        """The tier's name and a line in the band above row `row` (nothing on a tier's later rows)."""
        if row not in self.starts:
            return []
        tier, count = self.starts[row]
        y = row * self.row_h
        right = width - EDGE
        return [Shape("text", (self.left, y + (BAND - 6) / 2), fill=HEADER_INK, text=header_text(tier, count), size=13,
                      bold=True, anchor="w"),
                Shape("rect", (self.left, y + BAND - 6, right, y + BAND - 5), fill=HEADER_LINE)]


def picture_size(view_h):
    """(width, height, zoom, shrink) of the card picture for a view `view_h` tall: the saved picture's own
    size when one row fits, else shrunk (aspect kept) until it does."""
    room = max(MIN_VIEW_H, int(view_h)) - BAND - GAP - 2 * PAD
    zoom, shrink = scale_fraction(CARD_SIZE[1], room)
    return CARD_SIZE[0] * zoom // shrink, CARD_SIZE[1] * zoom // shrink, zoom, shrink


def grid(width, height, tiers):
    """The grid for a view width x height showing cards whose tiers are `tiers` (in list order)."""
    width, height = max(1, int(width)), max(1, int(height))
    picture = picture_size(height)
    fixed = 2 * PAD + picture[0] + TEXT_GAP     # the tile's width without its details column
    room = width - 2 * EDGE
    cols = max(1, (room + GAP) // (fixed + TEXT_MIN + GAP))
    card_w = max(fixed + 60, min(fixed + TEXT_MAX, (room - (cols - 1) * GAP) // cols))
    card_h = picture[1] + 2 * PAD
    left = max(EDGE, (width - (cols * card_w + (cols - 1) * GAP)) // 2)
    rows, starts, index = [], {}, 0
    while index < len(tiers):
        tier, end = tiers[index], index
        while end < len(tiers) and tiers[end] == tier:
            end += 1
        starts[len(rows)] = (tier, end - index)
        for first in range(index, end, cols):
            rows.append((tier, list(range(first, min(first + cols, end)))))
        index = end
    where = {i: (row, column) for row, (_, members) in enumerate(rows) for column, i in enumerate(members)}
    return Grid(cols, card_w, card_h, left, rows, starts, height, where, picture)
