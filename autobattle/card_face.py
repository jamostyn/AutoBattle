"""One minion card as plain shapes, in the shape a Battlegrounds player knows: the art oval at the top
with the tier stars above it, the name on a banner across the middle, the card text in the text box
below, the minion type on a plate at the bottom, attack bottom-left (gold) and health bottom-right (red).

No window here: `card_shapes` returns records (`Shape`) with coordinates; the Minions tab's canvas
(gui/minion_cards_view.py) and the offline picture tool (tools/card_view_mockup.py) draw the same records.
An "art" record names only a card id and the crop of its picture; the painter draws the picture (or the
record's note when there is none). Text is measured by a function the caller passes in. The frame is
drawn here, never copied from the game.
"""

import math
from dataclasses import dataclass

RATIO = 0.72                 # card width : height, like the game's cards
ART_ASPECT = 116 / 152       # width : height of the art oval cut from a whole-card picture (card_art.PORTRAIT)

BODY, FRAME = "#4b5162", "#23262e"
GOLD_FRAME, GOLD_BODY = "#e2b13c", "#5d5440"
RING = "#c9a44c"
PLATE, STAR = "#1d2333", "#f5c542"
BANNER, BANNER_EDGE, NAME = "#6b4a2b", "#3a2614", "#ffffff"
BOX, BOX_EDGE, INK = "#efe6cf", "#b8a77f", "#1b1b1b"
TYPE_PLATE, TYPE_TEXT, NOTE = "#23262e", "#f2f2f2", "#d4d8e0"
ATTACK, ATTACK_EDGE, HEALTH, HEALTH_EDGE = "#f2b01e", "#7a5a10", "#d93025", "#6b1510"
NO_ART, NO_ART_TEXT = "#3a3f4d", "#dde1e8"
SELECTED = "#1a73e8"

# Where each part sits, as parts of the card's height (top, bottom) unless named otherwise.
TIER_PLATE = (0.012, 0.078)
ART = (0.078, 0.47)
BANNER_BAND = (0.458, 0.54)
TEXT_BOX = (0.552, 0.82)
TYPE_BAND = (0.862, 0.932)
NOTE_Y = 0.968
BADGE_Y, BADGE_D, BADGE_X = 0.903, 0.165, 0.13   # centre height, diameter (of height), centre from each side (of width)
# Font sizes in pixels as parts of the card's height: (largest, smallest it shrinks to), never below FLOOR.
NAME_SIZE, TEXT_SIZE, TYPE_SIZE, NOTE_SIZE, STAT_SIZE = (0.05, 0.04), (0.045, 0.036), 0.036, 0.03, 0.08
FLOOR = {"name": 10, "text": 9, "type": 9, "note": 9, "stat": 14}
LINE = 1.22                  # line height = font size x this


@dataclass(frozen=True)
class Shape:
    """kind: "poly" (coords = x0, y0, x1, y1, ...), "oval" (box), "text" (x, y; centre-anchored unless
    `anchor`), "art" (box of the oval; `card_id`, and `text` = what to show without a picture)."""
    kind: str
    coords: tuple
    fill: str = ""
    outline: str = ""
    width: float = 0
    text: str = ""
    size: int = 0
    bold: bool = False
    anchor: str = "center"
    card_id: str = ""


# --- fitting text -----------------------------------------------------------------
def clip(text, measure, width):
    """One line: the text, or its start with "…" when it is wider than `width` (measure(text) -> pixels)."""
    if measure(text) <= width:
        return text
    dots = "…"
    while text and measure(text + dots) > width:
        text = text[:-1]
    return text.rstrip() + dots


def wrap(text, measure, width, max_lines):
    """The text as at most `max_lines` lines each no wider than `width`; when words are left over the
    last line ends in an ellipsis. A single word wider than the line is cut."""
    lines = []
    for paragraph in text.split("\n"):   # a line break in the text starts a new line
        line = ""
        for word in paragraph.split():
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
    return lines[:max_lines - 1] + [clip(lines[max_lines - 1] + " …", measure, width)]


def sizes(part, height):
    """Font pixel sizes to try for a part, largest first, none below its floor."""
    big, small = part if isinstance(part, tuple) else (part, part)
    top, bottom = round(big * height), round(small * height)
    return list(range(max(top, 1), max(bottom, 1) - 1, -1))


def fit_lines(text, measure, width, height, part, floor, card_h):
    """(size, lines, whole): the largest size (of `part` of the card's height `card_h`) whose wrapped lines
    fit a box `width` x `height`; at the smallest the text is cut with an ellipsis (whole False).
    measure(text, size) -> pixels."""
    tried = [max(s, floor) for s in sizes(part, card_h)] or [floor]
    for size in tried:
        rows = max(1, int(height // (size * LINE)))
        lines = wrap(text, lambda s, z=size: measure(s, z), width, 10 ** 6)
        if len(lines) <= rows:
            return size, lines, True
    size = tried[-1]
    rows = max(1, int(height // (size * LINE)))
    return size, wrap(text, lambda s: measure(s, size), width, rows), False


def fit_one_line(text, measure, width, part, height, floor, bold=True):
    """(size, line): the largest size at which `text` fits one line, else the smallest with an ellipsis."""
    tried = [max(s, floor) for s in sizes(part, height)] or [floor]
    for size in tried:
        if measure(text, size, bold) <= width:
            return size, text
    size = tried[-1]
    return size, clip(text, lambda s: measure(s, size, bold), width)


# --- shapes ------------------------------------------------------------------------
def rounded(x0, y0, x1, y1, radius, steps=4):
    """A rounded rectangle as polygon points."""
    radius = max(0.0, min(radius, (x1 - x0) / 2, (y1 - y0) / 2))
    points = []
    for cx, cy, start in ((x1 - radius, y0 + radius, -90), (x1 - radius, y1 - radius, 0),
                          (x0 + radius, y1 - radius, 90), (x0 + radius, y0 + radius, 180)):
        for step in range(steps + 1):
            angle = math.radians(start + 90 * step / steps)
            points += [cx + radius * math.cos(angle), cy + radius * math.sin(angle)]
    return tuple(points)


def star(cx, cy, r):
    """A five-pointed star (point up) as polygon points."""
    points = []
    for n in range(10):
        reach = r if n % 2 == 0 else r * 0.45
        angle = math.radians(-90 + 36 * n)
        points += [cx + reach * math.cos(angle), cy + reach * math.sin(angle)]
    return tuple(points)


def oval_corners(x0, y0, x1, y1, steps=10, spill=None):
    """The four pieces of a box outside the oval inside it, as polygons: drawn in the card's colour over a
    rectangular picture they leave only the oval showing. They reach `spill` pixels past the box (default:
    a tenth of its height) to hide a picture scaled a little larger than the oval."""
    cx, cy, a, b = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    spill = (y1 - y0) / 10 if spill is None else spill
    corners = []
    for corner_x, corner_y, start in ((x0 - spill, y0 - spill, 180), (x1 + spill, y0 - spill, 270),
                                      (x1 + spill, y1 + spill, 0), (x0 - spill, y1 + spill, 90)):
        arc = []
        for step in range(steps + 1):
            angle = math.radians(start + 90 * step / steps)
            arc += [cx + a * math.cos(angle), cy + b * math.sin(angle)]
        def out(px, py):   # the arc's end pushed out to the corner's edge: the mask also covers the box's sides
            return (corner_x, py) if abs(py - cy) < 1e-6 else (px, corner_y)
        corners.append((*out(arc[0], arc[1]), *arc, *out(arc[-2], arc[-1]), corner_x, corner_y))
    return corners


def note_size(text, measure, room, h):
    """The largest size up to 0.036 of the card's height (never below 8) at which `text` fits `room`."""
    size = max(8, round(0.036 * h))
    while size > 8 and measure(text, size, False) > room:
        size -= 1
    return size


def art_box(x, y, w, h):
    """(x0, y0, x1, y1) of the art oval on a card at x, y of size w x h."""
    top, bottom = y + ART[0] * h, y + ART[1] * h
    half = (bottom - top) * ART_ASPECT / 2
    return x + w / 2 - half, top, x + w / 2 + half, bottom


def card_shapes(face, x, y, w, h, measure, card_id="", picture_note="No picture", selected=False):
    """The shapes of one card. face: minion_cards.Face. measure(text, size, bold) -> pixels.
    Returns (shapes, whole): whole is False when the name or text had to be cut (the full text is then
    given on hover and in what Copy gives)."""
    golden = face.golden
    shapes, whole = [], True
    edge = max(2.0, 0.015 * w)
    shapes.append(Shape("poly", rounded(x, y, x + w, y + h, 0.06 * w), fill=GOLD_BODY if golden else BODY,
                        outline=GOLD_FRAME if golden else FRAME, width=max(3.0, 0.03 * w) if golden else edge))
    # the art oval, masked to an oval, with its ring
    box = art_box(x, y, w, h)
    shapes.append(Shape("art", box, fill=NO_ART, text=picture_note, size=note_size(picture_note, measure, 0.7 * (box[2] - box[0]), h),
                        card_id=card_id or ""))
    body = GOLD_BODY if golden else BODY
    shapes += [Shape("poly", corner, fill=body) for corner in oval_corners(*box)]
    shapes.append(Shape("oval", box, outline=GOLD_FRAME if golden else RING, width=max(2.5, 0.025 * w)))
    # tier stars on a plate over the top of the oval
    shapes += tier_shapes(face.tier, x + w / 2, y + TIER_PLATE[0] * h, y + TIER_PLATE[1] * h, w)
    # the name banner across the middle
    top, bottom = y + BANNER_BAND[0] * h, y + BANNER_BAND[1] * h
    notch = 0.05 * w
    left, right = x + 0.02 * w, x + 0.98 * w
    middle = (top + bottom) / 2
    shapes.append(Shape("poly", (left, top, right, top, right - notch, middle, right, bottom, left, bottom,
                                 left + notch, middle), fill=BANNER, outline=BANNER_EDGE, width=1))
    size, name = fit_one_line(face.name, measure, right - left - 0.18 * w, NAME_SIZE, h, FLOOR["name"])
    whole &= name == face.name
    shapes.append(Shape("text", (x + w / 2, middle), fill=NAME, text=name, size=size, bold=True))
    # the text box
    top, bottom = y + TEXT_BOX[0] * h, y + TEXT_BOX[1] * h
    left, right = x + 0.07 * w, x + 0.93 * w
    shapes.append(Shape("poly", rounded(left, top, right, bottom, 0.04 * w), fill=BOX, outline=BOX_EDGE, width=1))
    if face.text:
        pad = 0.035 * w
        size, lines, fitted = fit_lines(face.text, lambda s, z: measure(s, z, False), right - left - 2 * pad,
                                        bottom - top - 2 * pad, TEXT_SIZE, FLOOR["text"], h)
        whole &= fitted
        step = size * LINE
        first = (top + bottom) / 2 - step * (len(lines) - 1) / 2
        shapes += [Shape("text", (x + w / 2, first + n * step), fill=INK, text=line, size=size)
                   for n, line in enumerate(lines)]
    # the type plate, then the stats over the bottom corners
    kind = " · ".join(filter(None, ["Golden" if golden else "", face.types]))
    if kind:
        size = max(FLOOR["type"], round(TYPE_SIZE * h))
        top, bottom = y + TYPE_BAND[0] * h, y + TYPE_BAND[1] * h
        room = 0.46 * w   # between the attack and health badges
        label = clip(kind, lambda s: measure(s, size, True), room - 0.06 * w)
        half = min(room / 2, max(0.2 * w, (measure(label, size, True) + 0.06 * w) / 2))
        shapes.append(Shape("poly", rounded(x + w / 2 - half, top, x + w / 2 + half, bottom, (bottom - top) / 2),
                            fill=TYPE_PLATE, outline=GOLD_FRAME if golden else RING, width=1))
        shapes.append(Shape("text", (x + w / 2, (top + bottom) / 2), fill=TYPE_TEXT, text=label, size=size, bold=True))
    if face.note:
        size = round(NOTE_SIZE * h)
        if size >= FLOOR["note"]:
            shapes.append(Shape("text", (x + w / 2, y + NOTE_Y * h), fill=NOTE, text=clip(
                face.note, lambda s: measure(s, size, False), 0.5 * w), size=size))
    shapes += badge_shapes(face.attack, x + BADGE_X * w, y + BADGE_Y * h, BADGE_D * h, ATTACK, ATTACK_EDGE, INK)
    shapes += badge_shapes(face.health, x + (1 - BADGE_X) * w, y + BADGE_Y * h, BADGE_D * h, HEALTH, HEALTH_EDGE,
                           "#ffffff")
    if selected:
        shapes.append(Shape("poly", rounded(x - 2, y - 2, x + w + 2, y + h + 2, 0.06 * w + 2), outline=SELECTED,
                            width=max(3.0, 0.03 * w)))
    return shapes, whole


def tier_shapes(tier, cx, top, bottom, w):
    """The tier as that many stars on a dark plate, centred at cx."""
    count = max(1, min(int(tier), 7))
    height = bottom - top
    r = max(5.5, height * 0.36)
    gap = r * 2.05
    half = max(0.13 * w, count * gap / 2 + r * 0.6)
    shapes = [Shape("poly", rounded(cx - half, top, cx + half, bottom, height / 2), fill=PLATE, outline=RING, width=1)]
    first = cx - gap * (count - 1) / 2
    middle = (top + bottom) / 2
    shapes += [Shape("poly", star(first + n * gap, middle + r * 0.06, r), fill=STAR) for n in range(count)]
    return shapes


def badge_shapes(value, cx, cy, diameter, fill, edge, ink):
    r = diameter / 2
    size = max(FLOOR["stat"], round(diameter * STAT_SIZE / BADGE_D))
    return [Shape("oval", (cx - r, cy - r, cx + r, cy + r), fill=fill, outline=edge, width=max(1.5, diameter * 0.06)),
            Shape("text", (cx, cy), fill=ink, text=str(value), size=size, bold=True)]
