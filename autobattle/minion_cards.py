"""The Minions tab's card view, without a window: the card's size and grid, which cards a scroll
position shows, what one card says, how its text is cut to fit, and what the arrow keys do.

`gui/minion_cards_view.py` only draws these numbers; the same numbers draw the mock-up picture
(`tools/card_view_mockup.py`). Sizes are in pixels. Nothing here imports tkinter.
"""

import re
from dataclasses import dataclass

from . import vocabulary as V
from .card_file import plain_text
from .models import describe_effect

CARD_W, CARD_H = 260, 150
GAP = 8
CELL_W, CELL_H = CARD_W + GAP, CARD_H + GAP     # one card and the gap after it
PICTURE_BOX = (8, 8, 72, 100)                   # x, y, width, height of the picture's place on a card
TEXT_X, TEXT_RIGHT = 96, 252                    # the text column (rules text, name, types)
TEXT_TOP, TEXT_BOTTOM, TEXT_LINES = 44, 104, 4
KEYWORD_Y = 118
BADGE_Y = 132                                   # centre of the attack and health badges
TIER_COLOURS = {1: "#757575", 2: "#4caf50", 3: "#2196f3", 4: "#9c27b0", 5: "#ff9800", 6: "#e53935", 7: "#212121"}
OTHER_TIER = "#424242"
WHEEL_UNITS = 3                                 # scroll units per wheel notch
UNIT_PX = 50                                    # pixels per scroll unit (150 px per notch)


def tier_colour(tier):
    return TIER_COLOURS.get(tier, OTHER_TIER)


# --- the grid ----------------------------------------------------------------
def columns(width):
    """How many cards fit side by side in a view `width` wide (at least one)."""
    return max(1, int(width) // CELL_W)


def row_count(count, cols):
    return -(-count // cols) if count > 0 else 0


def cell_origin(index, cols):
    """Top left (x, y) of card `index` (0-based) in the scrolled area."""
    return (index % cols) * CELL_W, (index // cols) * CELL_H


def index_at(x, y, cols, count):
    """The card under a point of the scrolled area, or None (gap, past the last card, outside)."""
    if x < 0 or y < 0:
        return None
    column, row = int(x // CELL_W), int(y // CELL_H)
    if column >= cols or x % CELL_W >= CARD_W or y % CELL_H >= CARD_H:
        return None
    index = row * cols + column
    return index if index < count else None


def visible_range(top, height, cols, count):
    """(first, last) card index (inclusive) of the rows a view `height` tall, scrolled `top` down,
    shows plus one row either side; (0, -1) when there are no cards."""
    if count <= 0:
        return 0, -1
    first_row = max(0, int(top // CELL_H) - 1)
    last_row = int((top + height) // CELL_H) + 1
    return first_row * cols, min(count - 1, (last_row + 1) * cols - 1)


def total_height(count, cols):
    return row_count(count, cols) * CELL_H


def top_to_show(index, top, height, cols):
    """The scroll position (px) that has card `index` fully in view, moving as little as possible."""
    y = cell_origin(index, cols)[1]
    if y < top:
        return y
    if y + CARD_H > top + height:
        return max(0, y + CARD_H - height)
    return top


def move(index, key, cols, count, rows_in_view):
    """Where an arrow/Home/End/Page key takes the selection (None = nothing was selected: the first card)."""
    if count <= 0:
        return None
    if index is None:
        return 0
    step = {"Left": -1, "Right": 1, "Up": -cols, "Down": cols,
            "Prior": -cols * rows_in_view, "Next": cols * rows_in_view}.get(key)
    if key == "Home":
        return 0
    if key == "End":
        return count - 1
    if step is None:
        return index
    return min(count - 1, max(0, index + step))


# --- what a card says ----------------------------------------------------------
@dataclass
class Face:
    name: str
    tier: int
    attack: int
    health: int
    types: str
    text: str
    keywords: str


def card_text(raw):
    """A card file's rules text as plain words (no markup, no placeholder marks)."""
    return plain_text(raw.replace("&nbsp;", " ").replace("$", "").replace("#", ""))


def face(minion, info=None):
    """What the card shows for a library minion; `info` = its card in the card file, if it has one.
    Without card text (your own minions, or a plain card) the effects are written out in words."""
    text = card_text(info.text) if info is not None else ""
    if not text:
        text = "; ".join(describe_effect(e) for e in minion.effects)
    return Face(minion.name, minion.tier, minion.attack, minion.health, ", ".join(minion.types), text,
                ", ".join(V.display(k) for k in minion.keywords))


# --- fitting text -----------------------------------------------------------------
def clip(text, measure, width):
    """One line: the text, or its start with "..." when it is wider than `width` (measure(text) -> pixels)."""
    if measure(text) <= width:
        return text
    dots = "…"
    while text and measure(text + dots) > width:
        text = text[:-1]
    return text.rstrip() + dots


def wrap(text, measure, width, max_lines):
    """The text as at most `max_lines` lines each no wider than `width`; when words are left over the
    last line ends in an ellipsis. A single word wider than the line is cut."""
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if measure(trial) <= width:
            line = trial
            continue
        if line:
            lines.append(line)
        line = clip(word, measure, width)
    if line:
        lines.append(line)
    if len(lines) <= max_lines:
        return lines
    return lines[:max_lines - 1] + [clip(lines[max_lines - 1] + " \u2026", measure, width)]
