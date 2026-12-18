"""tables: one table model and every way to read and write it.

A `Table` is rows of cells (text + bold) and a count of header rows. It is
read from pasted HTML, tab-separated text or a markdown table, and written
as HTML (for a document, a spreadsheet, an email, or our own apps), RTF,
tab-separated text, spaced plain text, or markdown. `detect` finds a table in
what the clipboard holds. Pure logic, standard library only; the JSON files
in `shared/python/fixtures/tables/` hold the expected results and are shared
with the JavaScript twin, so keep the two in step.
"""
import html as _html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

# The setting's choices: (key, label in plain words).
FORMATS = (
    ("document", "Word or Google Docs"),
    ("spreadsheet", "Excel or Google Sheets"),
    ("email", "Email (Gmail, Outlook)"),
    ("plain", "Plain text"),
    ("ours", "This app (keeps everything)"),
)
HTML_STYLES = ("document", "spreadsheet", "email", "ours")


@dataclass(frozen=True)
class Cell:
    text: str = ""
    bold: bool = False


@dataclass
class Table:
    rows: list = field(default_factory=list)  # list of lists of Cell
    header_rows: int = 0

    def cell_count(self) -> int:
        return sum(len(r) for r in self.rows)

    def to_dict(self) -> dict:
        return {"header_rows": self.header_rows,
                "rows": [[{"text": c.text, "bold": c.bold} for c in r] for r in self.rows]}

    @classmethod
    def from_dict(cls, d: dict) -> "Table":
        rows = [[Cell(c["text"], bool(c.get("bold", False))) for c in r] for r in d["rows"]]
        return cls(rows, d.get("header_rows", 0))


def _flat(text: str) -> str:
    """One line: tabs and line breaks become spaces (they would break the cell grid)."""
    return re.sub(r"[\t\r\n]+", " ", text)


def _make(rows, header_rows) -> Table:
    """Pad short rows so the grid is rectangular."""
    width = max((len(r) for r in rows), default=0)
    rows = [list(r) + [Cell()] * (width - len(r)) for r in rows]
    return Table(rows, min(header_rows, len(rows)))


def _grid(table: Table) -> list:
    return _make(table.rows, table.header_rows).rows


# ---------------------------------------------------------------- reading

_BOLD_STYLE = re.compile(r"font-weight\s*:\s*(bold|bolder|[6-9]00)", re.I)
_VOID = {"br", "img", "hr", "meta", "link", "col", "input", "wbr"}
_BLOCKS = {"br", "p", "div", "li", "tr", "td", "th"}


class _TableParser(HTMLParser):
    """Reads the first table in the page; a table inside a cell is flattened to text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.done = False
        self.in_head = False
        self.rows, self.row_is_header = [], []
        self.row = self.row_th = None
        self.cell = None
        self.stack = []

    def _end_cell(self):
        c = self.cell
        if c is None:
            return
        text = " ".join("".join(c["parts"]).split())
        bold = c["bold"] > 0 and c["plain"] == 0
        self.row.append(Cell(text, bold))
        self.row.extend([Cell()] * (c["span"] - 1))
        self.row_th.append(c["th"])
        self.cell = None

    def _end_row(self):
        self._end_cell()
        if self.row:
            self.rows.append(self.row)
            self.row_is_header.append(self.in_head or all(self.row_th))
        self.row = self.row_th = None

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        if tag == "table":
            self.depth += 1
            return
        if self.depth == 0:
            return
        attrs = dict(attrs)
        if self.depth == 1:
            if tag == "thead":
                self.in_head = True
                return
            if tag == "tr":
                self._end_row()
                self.row, self.row_th = [], []
                return
            if tag in ("td", "th"):
                self._end_cell()
                if self.row is None:
                    self.row, self.row_th = [], []
                m = re.match(r"\d+", attrs.get("colspan") or "")
                span = min(int(m.group()), 50) if m else 1
                self.cell = {"parts": [], "bold": 0, "plain": 0, "th": tag == "th",
                             "span": max(span, 1)}
                self.stack = []
                return
        if self.cell is not None and tag in _BLOCKS:
            self.cell["parts"].append(" ")
        if tag in _VOID:
            return
        bold = tag in ("b", "strong") or bool(_BOLD_STYLE.search(attrs.get("style") or ""))
        self.stack.append((tag, bold))

    def handle_endtag(self, tag):
        if self.done:
            return
        if tag == "table":
            if self.depth:
                self.depth -= 1
                if self.depth == 0:
                    self._end_row()
                    self.done = True
            return
        if self.depth == 1:
            if tag in ("td", "th"):
                self._end_cell()
                return
            if tag == "tr":
                self._end_row()
                return
            if tag == "thead":
                self._end_row()
                self.in_head = False
                return
        if self.cell is not None and tag in _BLOCKS:
            self.cell["parts"].append(" ")
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        c = self.cell
        if self.done or c is None:
            return
        c["parts"].append(data)
        n = len("".join(data.split()))
        if any(b for _, b in self.stack):
            c["bold"] += n
        else:
            c["plain"] += n


def from_html(html: str) -> Table:
    """The first table in the HTML (empty table if there is none)."""
    p = _TableParser()
    p.feed(html or "")
    p.close()
    p._end_row()
    lead = 0
    for is_header in p.row_is_header:
        if not is_header:
            break
        lead += 1
    return _make(p.rows, lead)


def from_tsv(text: str) -> Table:
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    return _make([[Cell(c) for c in line.split("\t")] for line in lines], 0)


_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_BOLD_CELL = re.compile(r"^\*\*((?:(?!\*\*).)+)\*\*$")
_PIPE = re.compile(r"(?<!\\)\|")


def _is_separator(line: str) -> bool:
    return "|" in line and bool(_SEPARATOR.match(line))


def _split_md_row(line: str) -> list:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells = []
    for raw in _PIPE.split(line):
        text = raw.strip().replace("\\|", "|")
        m = _BOLD_CELL.match(text)
        cells.append(Cell(m.group(1), True) if m else Cell(text))
    return cells


def from_markdown(text: str) -> Table:
    """Rows are the lines holding a pipe; a `---` line under the first row marks a header."""
    lines = [l for l in (text or "").splitlines() if "|" in l]
    rows, header = [], False
    for i, line in enumerate(lines):
        if _is_separator(line):
            header = header or i == 1
            continue
        rows.append(_split_md_row(line))
    if header and rows and not any(c.text for c in rows[0]):
        rows.pop(0)  # the empty header our own to_markdown writes
        header = False
    return _make(rows, 1 if header else 0)


def detect(html: str | None, plain: str | None) -> Table | None:
    """The table held by the clipboard, or None.

    HTML wins: it needs a <table> with at least two cells. Plain text is a
    table when it has two or more lines with the same number (at least one)
    of tabs, or a markdown table (a pipe line followed by a `|---|` line).
    One line with a tab is not a table.
    """
    if html:
        t = from_html(html)
        if t.cell_count() >= 2:
            return t
    if plain:
        lines = plain.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        while lines and lines[-1] == "":
            lines.pop()
        counts = {l.count("\t") for l in lines}
        if len(lines) >= 2 and len(counts) == 1 and counts.pop() >= 1:
            return from_tsv(plain)
        if any(_is_separator(lines[i]) and "|" in lines[i - 1] for i in range(1, len(lines))):
            return from_markdown(plain)
    return None


# ---------------------------------------------------------------- writing

_BORDER = "border:1px solid #000000"
_STYLES = {
    # style -> (extra <table> attributes, table css, th css, td css)
    "document": ("", f"border-collapse:collapse;{_BORDER}",
                 f"{_BORDER};padding:2px 6px;font-weight:bold;text-align:left",
                 f"{_BORDER};padding:2px 6px"),
    "email": (' border="1" cellspacing="0" cellpadding="6"',
              f"border-collapse:collapse;{_BORDER};font-family:Arial,Helvetica,sans-serif;font-size:14px",
              f"{_BORDER};padding:6px 10px;font-weight:bold;text-align:left;background-color:#f2f2f2",
              f"{_BORDER};padding:6px 10px;text-align:left"),
    "spreadsheet": ("", "", "", ""),
}


def to_html(table: Table, style: str = "document") -> str:
    """HTML for the clipboard. Every style is inline (Gmail drops <style> blocks)."""
    if style not in HTML_STYLES:
        raise ValueError(f"unknown table style {style!r}")
    attrs, t_css, th_css, td_css = _STYLES["document" if style == "ours" else style]
    if style == "ours":
        attrs = ' data-ws-table="1"'

    def open_tag(tag, css, extra=""):
        return f'<{tag}{extra}{f" style={chr(34)}{css}{chr(34)}" if css else ""}>'

    out = [open_tag("table", t_css, attrs)]
    for i, row in enumerate(_grid(table)):
        head = i < table.header_rows
        tag, css = ("th", th_css) if head else ("td", td_css)
        out.append("<tr>")
        for c in row:
            text = _html.escape(_flat(c.text))
            out.append(f"{open_tag(tag, css)}{f'<b>{text}</b>' if c.bold else text}</{tag}>")
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def to_tsv(table: Table) -> str:
    return "\n".join("\t".join(_flat(c.text) for c in row) for row in table.rows)


def to_grid_text(table: Table) -> str:
    """Plain text with cells lined up in columns (for email text and plain boxes)."""
    g = [[_flat(c.text) for c in row] for row in _grid(table)]
    widths = [max(len(t) for t in col) for col in zip(*g)]
    return "\n".join("  ".join(t.ljust(w) for t, w in zip(row, widths)).rstrip() for row in g)


def to_markdown(table: Table) -> str:
    """A pipe table. Markdown has one header row: with none, an empty one is written
    (read back as no header); a second header row becomes a body row."""
    g = _grid(table)
    if not g:
        return ""

    def cell(c, bold_ok=True):
        t = _flat(c.text).replace("|", "\\|")
        return f"**{t}**" if c.bold and t and bold_ok else t

    def line(cells):
        return "| " + " | ".join(cells) + " |"

    head = g[0] if table.header_rows else [Cell()] * len(g[0])
    out = [line([cell(c) for c in head]), line(["---"] * len(g[0]))]
    out += [line([cell(c) for c in row]) for row in g[1:]] if table.header_rows else \
           [line([cell(c) for c in row]) for row in g]
    return "\n".join(out)


def _rtf_text(text: str) -> str:
    out = []
    for ch in _flat(text):
        n = ord(ch)
        if ch in "\\{}":
            out.append("\\" + ch)
        elif n < 128:
            out.append(ch)
        else:
            units = [n] if n < 0x10000 else [0xD800 + ((n - 0x10000) >> 10),
                                              0xDC00 + ((n - 0x10000) & 0x3FF)]
            out.extend(f"\\u{u - 65536 if u > 32767 else u}?" for u in units)
    return "".join(out)


def to_rtf(table: Table) -> str:
    """RTF with a real table (\\trowd rows of bordered cells), for Word, Pages, Outlook."""
    g = _grid(table)
    head = "{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fswiss Arial;}}\\f0\\fs22\n"
    if not g:
        return head + "}"
    edges, total = [], 0
    for col in zip(*g):
        total += max(900, 110 * max(len(c.text) for c in col) + 240)
        edges.append(total)
    border = "".join(f"\\clbrdr{s}\\brdrs\\brdrw10" for s in "tlbr")
    rows = []
    for i, row in enumerate(g):
        is_head = i < table.header_rows
        defs = "".join(f"{border}\\cellx{e}" for e in edges)
        cells = []
        for c in row:
            body = _rtf_text(c.text)
            cells.append("\\pard\\intbl " + (f"{{\\b {body}}}" if c.bold or is_head else body)
                         + "\\cell")
        rows.append("\\trowd\\trgaph108" + ("\\trhdr" if is_head else "") + defs
                    + "\n" + "".join(cells) + "\\row")
    return head + "\n".join(rows) + "\n\\pard\\par\n}"


def flavours(table: Table, fmt: str) -> dict:
    """What to put on the clipboard for a chosen format: plain, html, rtf (None = leave out)."""
    if fmt not in dict(FORMATS):
        raise ValueError(f"unknown table format {fmt!r}")
    return {
        "plain": to_grid_text(table) if fmt == "email" else to_tsv(table),
        "html": to_html(table, fmt) if fmt in HTML_STYLES else None,
        "rtf": to_rtf(table) if fmt in ("document", "ours") else None,
    }
