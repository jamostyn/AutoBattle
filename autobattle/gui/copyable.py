"""Every text a person can read can be copied (workspace rule "All shown text can be copied"). The one
home of the window's copy behaviour; every tab, dialog and the overlay use these pieces.

- `read_only_text`: a text area nobody can type into but anyone can select and copy (mouse, Cmd/Ctrl+C,
  Cmd/Ctrl+A, right-click Copy / Select all).
- `add_copy_menu`: right-click Copy for widgets that can't select text themselves (labels, a card on a
  canvas, a table row); `copy_everywhere` gives every label of the app that menu at once.
- `SelectableText`: stands in for a label whose text matters (status lines, results, notes, errors): it
  looks like the label but can be drag-selected and copied.
- `copyable_table` / `copyable_list`: Cmd/Ctrl+C and right-click Copy for tables and lists. A table is copied
  with formatted versions (HTML, RTF) beside its tab-separated text, so it pastes as a table, and the main
  window's status line says "Copied" for a moment (`tell_copies_to`); everything else is copied as plain text.
- `show_message`: a pop-up whose text is a copyable read-only text area with a Copy button (errors,
  notes, questions); never a plain message box.

Copying never makes read-only text editable. Nothing here decides WHAT is copied: the caller says.
"""

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from .. import compat
from .finger_scroll import scroll_area
from ..copy_text import (DEFAULT_TABLE_FORMAT, MESSAGE_LINES, MESSAGE_WIDTH, canvas_texts, copied_note,
                         message_lines, table_copy, wrapped_line_count)

COPY, SELECT_ALL = "Copy", "Select all"


def put_on_clipboard(widget, text):
    widget.clipboard_clear()
    widget.clipboard_append(text)


def label_text(widget):
    """What a label shows (its text, or its variable's), '' for anything else."""
    try:
        return str(widget.cget("text"))
    except tk.TclError:
        return ""


def add_copy_menu(widget, get_text, select_all=None):
    """Right-click on `widget` offers Copy (copies get_text(event); nothing when it returns '') and, when
    `select_all` is given, Select all. Returns the menu."""
    menu = tk.Menu(widget, tearoff=False)
    picked = {}

    def copy():
        text = get_text(picked.get("event"))
        if text:
            put_on_clipboard(widget, text)

    menu.add_command(label=COPY, command=copy)
    if select_all is not None:
        menu.add_command(label=SELECT_ALL, command=select_all)

    def show(event=None):
        picked["event"] = event
        if event is not None:
            menu.tk_popup(event.x_root, event.y_root)
        return "break"

    for click in compat.context_clicks():
        widget.bind(click, show, add="+")
    return menu


def copy_everywhere(root):
    """Every label in the app (ttk and plain, now and later) gets right-click Copy of its own text. Labels
    can't be selected by dragging; this is how their text is copied."""
    menu = tk.Menu(root, tearoff=False)
    clicked = {}
    menu.add_command(label=COPY, command=lambda: clicked.get("widget") is not None
                     and put_on_clipboard(root, label_text(clicked["widget"])))

    def show(event):
        if not label_text(event.widget):
            return None
        clicked["widget"] = event.widget
        menu.tk_popup(event.x_root, event.y_root)
        return "break"

    for kind in ("TLabel", "Label"):
        for click in compat.context_clicks():
            root.bind_class(kind, click, show, add="+")
    return menu


# --- read-only text areas -------------------------------------------------------------
def selected_or_all(text):
    """The text area's selected text, or all of it when nothing is selected."""
    try:
        return text.get("sel.first", "sel.last")
    except tk.TclError:
        return text.get("1.0", "end-1c")


def read_only_text(parent, **options):
    """A tk.Text that shows text read-only: it can't be typed into, but a click gives it the keyboard so
    Cmd/Ctrl+C and Cmd/Ctrl+A work, and right-click offers Copy / Select all. Fill it with `set_text`."""
    text = tk.Text(parent, **options)
    make_read_only(text)
    return text


def make_read_only(text):
    """Turn an existing tk.Text read-only and copyable (see read_only_text)."""
    text.configure(state="disabled", takefocus=True)
    scroll_area(text)   # wheel and trackpad gestures (left to Tk where Tk scrolls a text box itself)
    text.bind("<Button-1>", lambda *_: text.focus_set(), add="+")   # a disabled text never takes focus itself

    def select_all():
        text.tag_add("sel", "1.0", "end-1c")
        text.focus_set()
    text.bind("<<SelectAll>>", lambda *_: (select_all(), "break")[1])
    add_copy_menu(text, lambda *_: selected_or_all(text), select_all)
    return text


def set_text(text, value):
    """Replace a read-only text area's whole text (it stays read-only)."""
    text.configure(state="normal")
    text.delete("1.0", "end")
    text.insert("1.0", value)
    text.configure(state="disabled")


# --- labels that can be selected --------------------------------------------------------


def container_background(widget):
    """The colour behind a widget, for a text area that must look like the label it replaces. On a Mac
    each notebook page or labelled box inside another is drawn a shade darker (Tk's
    systemWindowBackgroundColor1..7); elsewhere the theme's frame colour."""
    try:
        if widget.tk.call("tk", "windowingsystem") == "aqua":
            depth, parent = 0, widget
            while parent is not None:
                if parent.winfo_class() in ("TNotebook", "TLabelframe"):
                    depth += 1
                parent = parent.master
            return "systemWindowBackgroundColor" + (str(min(depth, 7)) if depth else "")
        return ttk.Style(widget).lookup("TFrame", "background") or "SystemButtonFace"
    except tk.TclError:
        return "white"


class SelectableText(tk.Text):
    """A label's look (no border, the container's colour, the label font) with a text area's selection:
    drag to select, Cmd/Ctrl+C, Cmd/Ctrl+A, right-click Copy. Read-only. Takes a label's options: text or
    textvariable, wraplength (pixels; 0 = one line per text line), foreground, font, justify; `cget("text")`
    and `configure(text=...)` work as on a label. Its height follows the wrapped text."""

    OWN = ("text", "textvariable", "wraplength", "justify", "anchor")

    def __init__(self, parent, text="", textvariable=None, wraplength=0, foreground=None, font="TkDefaultFont",
                 justify="left", anchor=None, **options):
        self._font = tkfont.Font(root=parent, font=font) if not isinstance(font, tkfont.Font) else font
        self._wrap, self._value, self._var, self._trace = int(wraplength or 0), "", None, None
        options.setdefault("background", container_background(parent))
        super().__init__(parent, height=1, width=1, wrap="word" if wraplength else "none", font=self._font,
                         borderwidth=0, highlightthickness=0, relief="flat", padx=0, pady=0, takefocus=0,
                         cursor="xterm", **options)
        if foreground is not None:
            super().configure(foreground=foreground)
        make_read_only(self)
        super().configure(takefocus=0)
        self.tag_configure("all", justify=justify)
        self.bind("<Configure>", lambda *_: self._fit(), add="+")
        self.bind("<Destroy>", self._forget_var, add="+")
        if textvariable is not None:
            self._follow(textvariable)
        else:
            self._show(text)

    def _follow(self, var):
        self._forget_var()
        self._var = var
        self._trace = var.trace_add("write", lambda *_: self._show(var.get()))
        self._show(var.get())

    def _forget_var(self, event=None):
        if self._var is not None and self._trace is not None and (event is None or event.widget is self):
            try:
                self._var.trace_remove("write", self._trace)
            except tk.TclError:
                pass
            self._var = self._trace = None

    def _show(self, value):
        self._value = "" if value is None else str(value)
        super().configure(state="normal")
        self.delete("1.0", "end")
        self.insert("1.0", self._value, "all")
        super().configure(state="disabled")
        self._fit()

    def _fit(self):
        """Width from the wrap length (or the longest line), height from the lines the text takes at the wrap
        length, as a label: never from the width the window gives it (a height that followed the width
        grew the window's smallest size once it was narrowed)."""
        zero = max(1, self._font.measure("0"))
        if self._wrap:
            chars = max(1, self._wrap // zero)
            lines = wrapped_line_count(self._value, self._font.measure, chars * zero)
        else:
            longest = max((self._font.measure(line) for line in self._value.split("\n")), default=0)
            chars, lines = max(1, -(-longest // zero)), max(1, self._value.count("\n") + 1)
        if int(super().cget("width")) != chars or int(super().cget("height")) != lines:
            super().configure(width=chars, height=lines)

    def cget(self, key):
        if key == "text":
            return self._value
        if key == "wraplength":
            return self._wrap
        return super().cget(key)

    def configure(self, cnf=None, **options):
        if isinstance(cnf, dict):
            options = {**cnf, **options}
            cnf = None
        if "textvariable" in options:
            self._follow(options.pop("textvariable"))
        if "wraplength" in options:
            self._wrap = int(options.pop("wraplength") or 0)
            super().configure(wrap="word" if self._wrap else "none")
        if "justify" in options:
            self.tag_configure("all", justify=options.pop("justify"))
        options.pop("anchor", None)
        text = options.pop("text", None)
        result = super().configure(cnf, **options) if (options or cnf) else None
        if text is not None:
            self._show(text)
        elif "wraplength" not in options:
            self._fit()
        return result

    config = configure


class CopyableStatus(ttk.Frame):
    """A status line that can hold an error: SelectableText with a Copy button beside it, the button
    shown only while there is text. Takes SelectableText's options; pack or grid the frame."""

    def __init__(self, parent, textvariable, **options):
        super().__init__(parent)
        self.var = textvariable
        self.button = ttk.Button(self, text="Copy", width=5, command=lambda: put_on_clipboard(self, self.var.get()))
        self.text = SelectableText(self, textvariable=textvariable, **options)
        # the button's height is always kept, so the line never grows when the button appears
        ttk.Frame(self, width=0, height=self.button.winfo_reqheight()).pack(side="right")
        self.text.pack(side="left", fill="x", expand=True)
        self._trace = textvariable.trace_add("write", lambda *_: self._show_button())
        self.bind("<Destroy>", self._forget, add="+")
        self._show_button()

    def _show_button(self):
        wanted = bool(self.var.get().strip())
        if wanted and not self.button.winfo_manager():
            self.button.pack(side="right", anchor="n", padx=(6, 0), before=self.text)
        elif not wanted and self.button.winfo_manager():
            self.button.pack_forget()

    def _forget(self, event):
        if event.widget is self:
            try:
                self.var.trace_remove("write", self._trace)
            except tk.TclError:
                pass

    def cget(self, key):
        return self.text.cget(key) if key == "text" else super().cget(key)


# --- tables and lists ---------------------------------------------------------------------


_table_format = [lambda: DEFAULT_TABLE_FORMAT]   # where copied tables go; dev mode replaces it (use_table_format)


def use_table_format(get_format):
    """Copied tables follow get_format() (a key of copy_text.TABLE_FORMATS) from now on."""
    _table_format[0] = get_format


_copied_note = [None]   # say(text): where "Copied" is shown (the main window's status line); None: nowhere


def tell_copies_to(say):
    """Table copies call say(text) once the clipboard has them (AppShell: its status line)."""
    _copied_note[0] = say


def put_table(table, headings, rows):
    """Copy rows (and headings, when given) from `table` as a table: plain, HTML and RTF as the format
    asks. When the clipboard has it, the status line says so; if the formatted copy fails, the plain text
    is put there instead and the note says that."""
    copy = table_copy(headings, rows, _table_format[0]())

    def done(ok):
        if not ok:
            try:
                put_on_clipboard(table, copy["plain"])
            except tk.TclError:
                return     # the table is gone (the app is closing)
        if _copied_note[0] is not None:
            _copied_note[0](copied_note(ok))

    compat.write_clipboard(table, copy["plain"], html=copy["html"], rtf=copy["rtf"], on_done=done)


def copyable_table(table):
    """A ttk Treeview: Cmd/Ctrl+C copies the selected rows; right-click offers Copy row (the row under the
    pointer, selected or not) and Copy whole table (with its headings). Copies go through put_table. The
    right-click menu is `table.copy_menu`."""
    def values(item):   # a tree table's first column is the item's own text
        own = [table.item(item, "text")] if "tree" in str(table.cget("show")) else []
        return own + list(table.item(item, "values"))

    def headings():
        return [table.heading(column, "text") for column in table["columns"]]

    def copy_selected(*_):
        chosen = table.selection()
        if chosen:
            put_table(table, None, [values(i) for i in chosen])
        return "break"

    table.bind("<<Copy>>", copy_selected, add="+")
    scroll_area(table)   # wheel and trackpad gestures (left to Tk where Tk scrolls a table itself)
    menu = tk.Menu(table, tearoff=False)
    under = {}
    menu.add_command(label="Copy row", command=lambda: under.get("row") and put_table(
        table, None, [values(under["row"])]))
    menu.add_command(label="Copy whole table", command=lambda: put_table(
        table, headings(), [values(i) for i in _all_rows(table)]))
    table.copy_menu = menu

    def show(event):
        under["row"] = table.identify_row(event.y) or (table.selection() or [None])[0]
        menu.entryconfigure(0, state="normal" if under["row"] else "disabled")
        menu.tk_popup(event.x_root, event.y_root)
        return "break"

    for click in compat.context_clicks():
        table.bind(click, show, add="+")
    return table


def _all_rows(table, parent=""):
    for item in table.get_children(parent):
        yield item
        yield from _all_rows(table, item)


def copyable_list(listbox):
    """A Listbox: Cmd/Ctrl+C and right-click Copy give the selected entries, one per line."""
    def chosen(*_):
        return "\n".join(listbox.get(i) for i in listbox.curselection())

    def copy(*_):
        text = chosen()
        if text:
            put_on_clipboard(listbox, text)
        return "break"
    listbox.bind("<<Copy>>", copy, add="+")
    scroll_area(listbox)   # wheel and trackpad gestures (left to Tk where Tk scrolls a list itself)
    add_copy_menu(listbox, chosen)
    return listbox


# --- canvases -------------------------------------------------------------------------------


def _drawn_texts(canvas, items):
    found = []
    for item in items:
        if canvas.type(item) == "text":
            x, y = canvas.coords(item)[:2]
            found.append((x, y, canvas.itemcget(item, "text")))
    return canvas_texts(found)


def copyable_canvas(canvas, text_at=None):
    """A canvas's drawn text can be copied: right-click offers Copy (what is under the pointer:
    text_at(x, y) in canvas coordinates if given, else the texts drawn there) and Copy all text (every
    text in view); Cmd/Ctrl+C copies what text_at(None, None) gives (the selected thing), else all."""
    def under(event):
        x, y = canvas.canvasx(event.x), canvas.canvasy(event.y)
        if text_at is not None:
            return text_at(x, y)
        return _drawn_texts(canvas, canvas.find_overlapping(x - 2, y - 2, x + 2, y + 2))

    def everything():
        x, y = canvas.canvasx(0), canvas.canvasy(0)
        return _drawn_texts(canvas, canvas.find_overlapping(x, y, x + canvas.winfo_width(), y + canvas.winfo_height()))

    menu = tk.Menu(canvas, tearoff=False)
    picked = {}
    menu.add_command(label=COPY, command=lambda: picked.get("text") and put_on_clipboard(canvas, picked["text"]))
    menu.add_command(label="Copy all text", command=lambda: put_on_clipboard(canvas, everything()))

    def show(event):
        picked["text"] = under(event)
        menu.entryconfigure(0, state="normal" if picked["text"] else "disabled")
        menu.tk_popup(event.x_root, event.y_root)
        return "break"

    def copy(*_):
        text = (text_at(None, None) if text_at is not None else "") or everything()
        if text:
            put_on_clipboard(canvas, text)
        return "break"

    for click in compat.context_clicks():
        canvas.bind(click, show, add="+")
    canvas.bind("<<Copy>>", copy, add="+")
    canvas.bind("<Button-1>", lambda *_: canvas.focus_set(), add="+")   # the copy key goes to the clicked canvas
    return canvas


# --- message windows --------------------------------------------------------------------


class MessageWindow(ttk.Frame):
    """The content of a message window: the copyable text, then Copy and the answer buttons.
    on_answer(label) is called with the button pressed (Escape / closing = the last button)."""

    def __init__(self, parent, text, buttons=("OK",), on_answer=None):
        super().__init__(parent, padding=12)
        self.value, self.buttons = text, tuple(buttons)
        self.on_answer = on_answer or (lambda _: None)
        row = ttk.Frame(self)
        row.pack(side="bottom", fill="x", pady=(8, 0))   # packed first: never cut off
        ttk.Button(row, text="Copy", command=self.copy).pack(side="left")
        self.answer_buttons = []
        for label in reversed(self.buttons):
            button = ttk.Button(row, text=label, command=lambda chosen=label: self.on_answer(chosen))
            button.pack(side="right", padx=(6, 0))
            self.answer_buttons.insert(0, button)
        box = ttk.Frame(self)
        box.pack(fill="both", expand=True)
        self.text = read_only_text(box, width=MESSAGE_WIDTH, height=message_lines(text), wrap="word",
                                   relief="flat", borderwidth=0, highlightthickness=0,
                                   background=_background(parent))
        bar = ttk.Scrollbar(box, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        if message_lines(text) >= MESSAGE_LINES[1]:
            bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        set_text(self.text, text)

    def copy(self):
        put_on_clipboard(self, self.value)


def _background(widget):
    try:
        return ttk.Style(widget).lookup("TFrame", "background") or widget.cget("background")
    except tk.TclError:
        return "white"


def show_message(parent, title, text, buttons=("OK",), wait=True):
    """A pop-up over `parent` showing `text` copyable, with Copy and `buttons`. Returns the button pressed
    (Escape or closing the window = the last one) once it closes; wait=False returns the window at once
    (tests)."""
    window = tk.Toplevel(parent)
    window.title(title)
    try:
        if parent.winfo_toplevel().winfo_viewable():   # a hidden main window would hide its transient too
            window.transient(parent.winfo_toplevel())
    except tk.TclError:
        pass
    answer = {"label": buttons[-1]}

    def done(label):
        answer["label"] = label
        window.destroy()

    content = MessageWindow(window, text, buttons, on_answer=done)
    content.pack(fill="both", expand=True)
    window.protocol("WM_DELETE_WINDOW", lambda: done(buttons[-1]))
    window.bind("<Escape>", lambda *_: done(buttons[-1]))
    window.bind("<Return>", lambda *_: done(buttons[0]) if window.focus_get() is not content.text else None)
    window.content = content
    if not wait:
        return window
    content.answer_buttons[0].focus_set()
    try:
        window.grab_set()
    except tk.TclError:   # another window holds the grab: the message still shows
        pass
    window.wait_window()
    return answer["label"]
