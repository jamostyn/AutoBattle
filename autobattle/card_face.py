"""One minion's tile in the Minions tab as plain shapes: the whole card picture on the left (the game's own
card, uncropped), and beside it the name with the tier in a circle, the types, the card text, and attack
(gold circle) and health (red square) at the bottom.

No window here: `tile_shapes` returns records (`Shape`) with coordinates; the Minions tab's canvas
(gui/minion_cards_view.py) and the offline picture tool (tools/card_view_mockup.py) draw the same records.
An "art" record names only a card id and the scale of its picture; the painter draws the picture (or the
record's note when there is none). Text is measured by a function the caller passes in.
"""

from dataclasses import dataclass

PAD = 8                       # pixels inside the tile's edge
TEXT_GAP = 14                 # between the picture and the details
NAME_SIZE, TYPE_SIZE, TEXT_SIZE, NOTE_SIZE, NUMBER_SIZE, TIER_SIZE = 16, 13, 13, 12, 15, 13
LINE = 1.3                    # line height = font size x this
TIER_R, BADGE_D = 13, 30      # tier circle radius; attack circle / health square size

TILE, TILE_EDGE = "#ffffff", "#c8c8c8"
CHOSEN, CHOSEN_EDGE = "#eaf2ff", "#1a73e8"
GOLD_EDGE = "#d4a017"
INK, GREY = "#1b1b1b", "#666666"
ATTACK, HEALTH = "#f2b01e", "#d93025"
NO_ART, NO_ART_TEXT = "#e8e8e8", "#888888"
TIER_COLOURS = {1: "#757575", 2: "#4caf50", 3: "#2196f3", 4: "#9c27b0", 5: "#ff9800", 6: "#e53935", 7: "#212121"}
OTHER_TIER = "#424242"


@dataclass(frozen=True)
class Shape:
    """kind: "rect" (x0, y0, x1, y1), "oval" (box), "text" (x, y; anchored at `anchor`), "art" (the
    picture's box; `card_id`, `scale` = (zoom, shrink) of the saved picture, `text` = what to show without
    a picture)."""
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
    scale: tuple = ()


def tier_colour(tier):
    return TIER_COLOURS.get(tier, OTHER_TIER)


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
    last line ends in an ellipsis. A single word wider than the line is cut. A line break in the text
    starts a new line (keywords stay on their own lines, as on the card)."""
    lines = []
    for paragraph in text.split("\n"):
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


def fit(text, measure, width, rows):
    """(lines, whole): `text` wrapped into at most `rows` lines; whole is False when anything was cut."""
    full = wrap(text, measure, width, 10 ** 6)
    if len(full) <= rows and not any(line.endswith("…") for line in full if "…" not in text):
        return full, True
    return wrap(text, measure, width, rows), False


# --- shapes ------------------------------------------------------------------------
def tile_shapes(face, x, y, w, h, picture, measure, card_id="", picture_note="No picture", selected=False):
    """The shapes of one tile at x, y of size w x h. face: minion_cards.Face; picture: (width, height,
    zoom, shrink) of the whole card picture; measure(text, size, bold) -> pixels.
    Returns (shapes, whole): whole is False when the name or text had to be cut (the full text is then
    given on hover and in what Copy gives)."""
    pic_w, pic_h, zoom, shrink = picture
    edge = CHOSEN_EDGE if selected else GOLD_EDGE if face.golden else TILE_EDGE
    shapes = [Shape("rect", (x, y, x + w, y + h), fill=CHOSEN if selected else TILE, outline=edge,
                    width=3 if selected else 2 if face.golden else 1)]
    box = (x + PAD, y + PAD, x + PAD + pic_w, y + PAD + pic_h)
    shapes.append(Shape("art", box, fill=NO_ART, text=picture_note, size=TYPE_SIZE, card_id=card_id or "",
                        scale=(zoom, shrink)))
    left, right = box[2] + TEXT_GAP, x + w - PAD
    room = max(1, right - left)
    # the tier in a circle, top right; the name beside it (two lines at most)
    cx, cy = right - TIER_R, y + PAD + TIER_R
    shapes.append(Shape("oval", (cx - TIER_R, cy - TIER_R, cx + TIER_R, cy + TIER_R), fill=tier_colour(face.tier)))
    shapes.append(Shape("text", (cx, cy), fill="#ffffff", text=str(face.tier), size=TIER_SIZE, bold=True))
    name_room = max(1, room - 2 * TIER_R - 6)
    names, whole = fit(face.name, lambda s: measure(s, NAME_SIZE, True), name_room, 2)
    top = y + PAD
    for line in names:
        shapes.append(Shape("text", (left, top), fill=INK, text=line, size=NAME_SIZE, bold=True, anchor="nw"))
        top += NAME_SIZE * LINE
    top = max(top, cy + TIER_R) + 2
    # types (and "Golden"), then the small note (the card id when two cards share a name, "Your minion")
    kind = " · ".join(filter(None, ["Golden" if face.golden else "", face.types]))
    for text, size in ((kind, TYPE_SIZE), (face.note, NOTE_SIZE)):
        if text:
            line = clip(text, lambda s, z=size: measure(s, z, False), room)
            whole &= line == text
            shapes.append(Shape("text", (left, top), fill=GREY, text=line, size=size, anchor="nw"))
            top += size * LINE
    # attack and health at the bottom of the details
    middle = y + h - PAD - BADGE_D / 2
    r = BADGE_D / 2
    shapes.append(Shape("oval", (left, middle - r, left + BADGE_D, middle + r), fill=ATTACK))
    shapes.append(Shape("text", (left + r, middle), fill=INK, text=str(face.attack), size=NUMBER_SIZE, bold=True))
    shapes.append(Shape("rect", (right - BADGE_D, middle - r, right, middle + r), fill=HEALTH))
    shapes.append(Shape("text", (right - r, middle), fill="#ffffff", text=str(face.health), size=NUMBER_SIZE,
                        bold=True))
    # the card text between them
    if face.text:
        top += 6
        step = TEXT_SIZE * LINE
        rows = max(1, int((middle - r - 6 - top) // step))
        lines, fitted = fit(face.text, lambda s: measure(s, TEXT_SIZE, False), room, rows)
        whole &= fitted
        for n, line in enumerate(lines):
            shapes.append(Shape("text", (left, top + n * step), fill=INK, text=line, size=TEXT_SIZE, anchor="nw"))
    return shapes, whole
