"""Small window pieces shared by every tab: pop-ups, number boxes, tables, dialogs."""

import threading
import tkinter as tk
from tkinter import filedialog, simpledialog, ttk

from ..models import DataError
from .copyable import copyable_table, show_message
from .window_fit import fit_window

PAD = 6  # space in pixels around and between widgets
POLL_MS = 100  # how often a window checks whether background work finished


def in_background(widget, work, done):
    """Run work() on a thread (it must touch no widgets), then call
    done(value, error) back on the window's own thread. Any failure becomes
    a DataError with its message, so nothing is lost silently.

    The work (and the window objects it holds) is let go on the window's thread, never on the
    worker: a worker dropping the last reference frees Tk variables there, and Tk fails ("main
    thread is not in main loop"). So the check runs on the main window, which outlives a closed
    dialog, and keeps the work until the thread ends; a closed widget gets no done()."""
    result, held = {}, {"work": work}
    root = widget._root()

    def run():
        try:
            result["value"] = held["work"]()
        except DataError as problem:
            result["error"] = problem
        except Exception as problem:  # disk full, network, a bad file: say what happened
            result["error"] = DataError(f"{type(problem).__name__}: {problem}")

    thread = threading.Thread(target=run, daemon=True)

    def check():
        if thread.is_alive():
            root.after(POLL_MS, check)
            return
        held.clear()               # freed here, on the window's thread
        if widget.winfo_exists():
            done(result.get("value"), result.get("error"))
    thread.start()
    root.after(POLL_MS, check)
    return thread


class Prompts:
    """Pop-up questions, every text copyable (copyable.show_message). Tests swap in a fake so no pop-up
    ever appears."""

    def __init__(self, parent):
        self.parent = parent

    def error(self, text):
        show_message(self.parent, "Problem", text)

    def info(self, text):
        show_message(self.parent, "Autobattler Helper", text)

    def confirm(self, text):
        return show_message(self.parent, "Please confirm", text, buttons=("Yes", "No")) == "Yes"

    def open_file(self, title):
        """A file path the user picks, or '' if they cancel."""
        return filedialog.askopenfilename(title=title, parent=self.parent) or ""

    def text(self, title, prompt, initial=""):
        return simpledialog.askstring(title, prompt, initialvalue=initial, parent=self.parent)


def guarded(prompts, action):
    """Wrap a button action so a DataError becomes a pop-up, not a crash."""
    def run(*_):
        try:
            return action()
        except DataError as problem:
            prompts.error(str(problem))
            return None
    return run


def read_int(var, label):
    """Whole number from a text box. Ranges are checked later by models.py."""
    raw = var.get().strip()
    try:
        return int(raw)
    except ValueError:
        raise DataError(f"{label} must be a whole number, got {raw!r}.") from None


def number_box(parent, var, low, high, width=6, command=None):
    return ttk.Spinbox(parent, from_=low, to=high, textvariable=var, width=width,
                       command=command)


def make_table(parent, columns, height=6):
    """A table with a scrollbar. columns: (key, heading, width) triples.
    Returns (frame to place, table)."""
    frame = ttk.Frame(parent)
    table = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings",
                         height=height, selectmode="browse")
    for key, heading, width in columns:
        table.heading(key, text=heading)
        table.column(key, width=width, stretch=key == columns[-1][0])
    bar = ttk.Scrollbar(frame, orient="vertical", command=table.yview)
    table.configure(yscrollcommand=bar.set)
    table.pack(side="left", fill="both", expand=True)
    bar.pack(side="right", fill="y")
    copyable_table(table)
    return frame, table


def fill_table(table, rows, keep=None):
    """Replace a table's rows. rows: (row id, values). Re-selects `keep` if still there."""
    table.delete(*table.get_children())
    for row_id, values in rows:
        table.insert("", "end", iid=row_id, values=values)
    if keep is not None and table.exists(keep):
        table.selection_set(keep)
        table.see(keep)


def selected_id(table, what):
    chosen = table.selection()
    if not chosen:
        raise DataError(f"Select {what} first.")
    return chosen[0]


def button_row(parent, buttons):
    """A row of buttons. buttons: (label, action) pairs."""
    row = ttk.Frame(parent)
    for label, action in buttons:
        ttk.Button(row, text=label, command=action).pack(side="left", padx=(0, PAD))
    return row


def build_dialog(parent, title, make_content, hidden=False):
    """The window of a dialog, sized from its content (window_fit.py): it can never be made smaller than
    what it holds, and a content with a `preferred_size` (width, height) starts that big, cut to the
    screen. hidden: not shown (tests show it themselves)."""
    window = tk.Toplevel(parent)
    if hidden:
        window.withdraw()
    else:
        window.transient(parent.winfo_toplevel())
    window.title(title)
    content = make_content(window, window.destroy)
    content.pack(fill="both", expand=True, padx=PAD * 2, pady=PAD * 2)
    fit_window(window, getattr(content, "preferred_size", None))
    return window


def open_dialog(parent, title, make_content):
    """Open a window on top of parent holding make_content(window, close).
    Blocks clicks on the main window until it closes."""
    window = build_dialog(parent, title, make_content)
    window.grab_set()
    return window


def open_beside(parent, title, make_content):
    """As open_dialog, but the main window (and the overlay) stay usable: for work that takes a while."""
    return build_dialog(parent, title, make_content)
