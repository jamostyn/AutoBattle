"""Every text a person can read can be copied (workspace rule "All shown text can be copied"). The one
home of the window's copy behaviour; every tab, dialog and the overlay use these pieces.

- `read_only_text`: a text area nobody can type into but anyone can select and copy (mouse, Cmd/Ctrl+C,
  Cmd/Ctrl+A, right-click Copy / Select all).
- `add_copy_menu`: right-click Copy for widgets that can't select text themselves (labels, a card on a
  canvas, a table row); `copy_everywhere` gives every label of the app that menu at once.
- `show_message`: a pop-up whose text is a copyable read-only text area with a Copy button (errors,
  notes, questions); never a plain message box.

Copying never makes read-only text editable. Nothing here decides WHAT is copied: the caller says.
"""

import tkinter as tk
from tkinter import ttk

from .. import compat

COPY, SELECT_ALL = "Copy", "Select all"
MESSAGE_WIDTH = 72        # characters: a message window's text area
MESSAGE_LINES = (3, 18)   # fewest and most lines it shows at once (longer texts scroll)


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

    def show(event):
        picked["event"] = event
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
    text.bind("<Button-1>", lambda _: text.focus_set(), add="+")   # a disabled text never takes focus itself

    def select_all():
        text.tag_add("sel", "1.0", "end-1c")
        text.focus_set()
    text.bind("<<SelectAll>>", lambda _: (select_all(), "break")[1])
    add_copy_menu(text, lambda _: selected_or_all(text), select_all)
    return text


def set_text(text, value):
    """Replace a read-only text area's whole text (it stays read-only)."""
    text.configure(state="normal")
    text.delete("1.0", "end")
    text.insert("1.0", value)
    text.configure(state="disabled")


# --- message windows --------------------------------------------------------------------
def message_lines(value, width=MESSAGE_WIDTH):
    """How many lines tall a message window's text area is: the text's lines (long ones wrap), kept
    within MESSAGE_LINES."""
    rows = sum(max(1, -(-len(line) // width)) for line in value.split("\n"))
    low, high = MESSAGE_LINES
    return max(low, min(high, rows))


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
    window.bind("<Escape>", lambda _: done(buttons[-1]))
    window.bind("<Return>", lambda _: done(buttons[0]) if window.focus_get() is not content.text else None)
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
