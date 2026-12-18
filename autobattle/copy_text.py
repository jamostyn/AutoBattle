"""The text a copy action puts on the clipboard, and the line counts copyable text areas need: no
window here (gui/copyable.py does the copying; this decides the words and the measuring).

Tables are copied with formatted versions beside the plain text (the shared `tables` part decides them),
so a pasted table stays a table in a document, a spreadsheet or an email."""

from workspace_shared import use_part

tables = use_part("tables", "autobattle")

MESSAGE_WIDTH = 72        # characters: a message window's text area
MESSAGE_LINES = (3, 18)   # fewest and most lines it shows at once (longer texts scroll)
TABLE_FORMATS = tables.FORMATS          # (key, label): where a copied table is meant to be pasted
DEFAULT_TABLE_FORMAT = "document"
COPIED, COPIED_PLAIN = "Copied", "Copied as plain text"
NOTE_MS = 1500            # how long the note stays on the table


def wrapped_line_count(text, measure, width):
    """How many lines `text` takes wrapped at words to `width` pixels (measure(s) -> pixels), as a text area
    wraps it; a word wider than the line takes its own lines. At least 1."""
    total = 0
    for paragraph in text.split("\n"):
        lines, line = 1, ""
        for word in paragraph.split(" "):
            trial = f"{line} {word}" if line else word
            if measure(trial) <= width or not line:
                line = trial
                while measure(line) > width and len(line) > 1:   # one long word: Tk breaks it
                    lines += 1
                    cut = len(line)
                    while cut > 1 and measure(line[:cut]) > width:
                        cut -= 1
                    line = line[cut:]
                continue
            lines += 1
            line = word
        total += lines
    return max(1, total)


def table_of(headings, rows):
    """Rows (headings first, bold, when given) as the shared table model."""
    head = [[tables.Cell(str(h), True) for h in headings]] if headings else []
    body = [[tables.Cell(str(value)) for value in row] for row in rows]
    return tables.Table(head + body, len(head))


def table_copy(headings, rows, fmt=DEFAULT_TABLE_FORMAT):
    """What copying these rows puts on the clipboard in format `fmt` (a key of TABLE_FORMATS): a dict of
    plain (tab-separated, pastes into a spreadsheet), html and rtf (None = left out)."""
    return tables.flavours(table_of(headings, rows), fmt)


def copied_note(ok):
    """The short note a table shows once its copy is on the clipboard; ok False: only the plain text made it."""
    return COPIED if ok else COPIED_PLAIN


def canvas_texts(items):
    """Texts drawn on a canvas, in reading order: items are (x, y, text); top to bottom, then left to
    right, lines that start within a few pixels of each other read as one row."""
    rows = []
    for x, y, text in sorted(items, key=lambda item: (item[1], item[0])):
        if not text:
            continue
        if rows and abs(rows[-1][0] - y) <= 4:
            rows[-1][1].append((x, text))
        else:
            rows.append([y, [(x, text)]])
    return "\n".join("  ".join(text for _, text in sorted(row)) for _, row in rows)


def message_lines(value, width=MESSAGE_WIDTH):
    """How many lines tall a message window's text area is: the text's lines (long ones wrap), kept
    within MESSAGE_LINES."""
    rows = sum(max(1, -(-len(line) // width)) for line in value.split("\n"))
    low, high = MESSAGE_LINES
    return max(low, min(high, rows))
