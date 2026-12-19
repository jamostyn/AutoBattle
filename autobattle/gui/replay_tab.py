"""Game replay tab: pick a game log, then a game and a turn; shows the
taverns seen, buys, sells, level-ups, the fight and its result (page "Turn"),
every player as the fight began (page "Opponents") and your refreshes with
the gold before each (page "Refreshes"; rows from opponents.py). Each log
can be marked keep / get rid of (undecided until the user marks it)."""

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from ..card_file import load_cards
from .. import export_folder
from ..export_game import export_game
from ..game_record import GAMES_DIR, convert_log, is_record, read_stories as read_record_stories
from ..game_story import describe_game, describe_turn, read_stories, turn_summary
from ..log_archive import (ARCHIVE_DIR, DECISION_LABELS, DROP, KEEP, all_logs, delete_dropped,
                           load_decisions, session_of, set_decision, still_there)
from ..models import DataError
from .. import opponents
from .copyable import CopyableStatus, copyable_table, read_only_text
from .battle_view import BattleViewer
from .best_order_window import BestOrderWindow, open_order_window
from .widgets import PAD, in_background, button_row, guarded, open_beside, open_dialog
from .window_fit import ScrollArea, limit_panes



def _read_file(path):
    """Runs in the background thread: touches no widgets."""
    try:
        if is_record(path):   # a saved game record (game_record.py)
            return read_record_stories(path), None
        with open(path, encoding="utf-8", errors="replace") as log:
            return read_stories(log), None
    except OSError as problem:
        return None, DataError(f"Could not read the game log {path}: {problem}")


def _card_names():
    """Card id -> name from the private card file, for cards the log kept
    hidden. Empty if there is no card file."""
    try:
        return {card_id: info.name for card_id, info in load_cards().items()}
    except (DataError, OSError):
        return {}


def _cards():
    """The card file (only for the lobby types in a record). {} if there is none."""
    try:
        return load_cards()
    except (DataError, OSError):
        return {}


# Column widths of the Opponents and Refreshes tables (pixels; unnamed columns hold numbers). The tables sit in
# scroll areas that ask for at most TABLE_ROOM (width, height), so these widths never widen the replay pane:
# its pages ask about as much as the old 40-character turn text did.
NUMBER_WIDTH = 50
LOBBY_WIDTHS = {"Player": 150, "Hero": 130, "Hero power": 130, "Health": 100, "Last board seen": 300,
                "Minion types": 160}
TABLE_ROOM = (260, 120)   # 8 rows of at least 15 px plus the headings are always taller
TABLE_ROWS = 8   # a solo or Duos lobby is 8 players
REFRESH_WIDTHS = {"Refresh": 80, "Gold before": 110, "Tier": 80}


def table_room_is_full(headings, widths):
    """Whether a table's columns are at least TABLE_ROOM wide, so its scroll area asks exactly TABLE_ROOM."""
    return sum(widths.get(h, NUMBER_WIDTH) for h in headings) >= TABLE_ROOM[0]


SHOW_ALL = "all"
RECORD_LABEL = "saved game"
EXPORT_TITLE = "Choose the folder for test copies"


class ReplayTab(ttk.Frame):
    """Logs (newest first) -> games -> turns, and the chosen turn as text."""

    def __init__(self, parent, prompts, logs=all_logs, read=_read_file, names=_card_names,
                 archive=ARCHIVE_DIR, export=export_game, dialog=open_dialog, viewer=BattleViewer,
                 games=GAMES_DIR, convert=convert_log, pick_folder=None, folders=export_folder,
                 beside=open_beside, orderer=BestOrderWindow, cards=None):
        super().__init__(parent, padding=PAD)
        self.prompts = prompts
        self.archive = archive
        self.export = export
        self.dialog = dialog
        self.viewer = viewer
        self.beside, self.orderer = beside, orderer   # the "Best order" window, which leaves this one usable
        self.folders = folders   # the test-copy folder setting (export_folder)
        self.pick_folder = pick_folder or (lambda: filedialog.askdirectory(parent=self, title=EXPORT_TITLE))
        self.games, self.convert = games, convert   # the saved game records' folder; log -> records
        self.read_path = None   # the file last read: the fight viewer opens it again
        self.after_read = None  # called after the person's own read finished (Back / Forward uses it)
        self._then = None       # called when the read in progress finishes, however it ends (a Back / Forward step)
        self.show_choice = tk.StringVar(value=SHOW_ALL)
        self.find = logs
        self.read = read
        self.load_names = names
        self.names = None      # card id -> name, loaded on first use
        self.load_cards = cards or _cards   # the card file, for minion types and hero power names
        self.cards = self.powers = None     # loaded on first use
        self.lobby_note = tk.StringVar()
        self.logs = []
        self.labels = []   # the list's lines, kept here: a combobox hands a lone line back as one string
        self.stories = []
        self.log_choice = tk.StringVar()
        self.status = tk.StringVar(value="Pick a game log and press Read.")
        self._layout()
        self.refresh()

    def _layout(self):
        # Groups: what works on all logs (top row), what works on the log chosen in the list (second row),
        # what works on the turn chosen in the tree (under the tree).
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Game log").pack(side="left")
        self.log_box = ttk.Combobox(top, textvariable=self.log_choice, state="readonly", width=34)
        self.log_box.pack(side="left", padx=PAD)
        ttk.Label(top, text="Show").pack(side="left")
        show = ttk.Combobox(top, textvariable=self.show_choice, state="readonly", width=12,
                            values=[SHOW_ALL, *DECISION_LABELS.values()])
        show.pack(side="left", padx=PAD)
        show.bind("<<ComboboxSelected>>", lambda _: guarded(self.prompts, self.refresh)())
        button_row(top, [("Other file ...", guarded(self.prompts, self.read_other)),
                         ("Look again", guarded(self.prompts, self.refresh)),
                         ("Delete 'get rid of' copies ...", guarded(self.prompts, self.delete_dropped))]
                   ).pack(side="left")
        chosen = ttk.LabelFrame(self, text="Chosen game log", padding=PAD)
        chosen.pack(fill="x", pady=(PAD, 0))
        button_row(chosen, [("Read", guarded(self.prompts, self.read_chosen)),
                            ("Keep", guarded(self.prompts, lambda: self.mark(KEEP))),
                            ("Get rid of", guarded(self.prompts, lambda: self.mark(DROP))),
                            ("Undecided", guarded(self.prompts, lambda: self.mark(None))),
                            ("Save a test copy", guarded(self.prompts, self.export_chosen)),
                            ("Save game records", guarded(self.prompts, self.convert_chosen))
                            ]).pack(anchor="w")
        CopyableStatus(self, textvariable=self.status, foreground="gray", wraplength=700,
                  justify="left").pack(fill="x", pady=(PAD, 0))
        body = self.body = tk.PanedWindow(self, orient="horizontal", sashwidth=6, sashrelief="raised")
        body.pack(fill="both", expand=True, pady=PAD)
        left = ttk.Frame(body)
        button_row(left, [("Watch this fight", guarded(self.prompts, self.watch_selected)),
                          ("Best order", guarded(self.prompts, self.order_selected))]
                   ).pack(side="bottom", anchor="w", pady=(PAD, 0))
        tree_box = ttk.Frame(left)
        tree_box.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_box, show="tree", selectmode="browse", height=6)
        self.tree.column("#0", width=150)
        bar = ttk.Scrollbar(tree_box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.show_selected())
        copyable_table(self.tree)
        right = self.pages = ttk.Notebook(body)
        turn_page = ttk.Frame(right)
        self.text = read_only_text(turn_page, wrap="word", width=1, height=8)
        text_bar = ttk.Scrollbar(turn_page, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=text_bar.set)
        text_bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        right.add(turn_page, text="Turn")
        lobby_page = ttk.Frame(right)
        CopyableStatus(lobby_page, textvariable=self.lobby_note, foreground="gray", wraplength=TABLE_ROOM[0],
                       justify="left").pack(side="bottom", fill="x")
        self.lobby = self._table(lobby_page, opponents.LOBBY_HEADINGS, LOBBY_WIDTHS)
        right.add(lobby_page, text="Opponents")
        refresh_page = ttk.Frame(right)
        self.refreshes = self._table(refresh_page, opponents.REFRESH_HEADINGS, REFRESH_WIDTHS)
        right.add(refresh_page, text="Refreshes")
        body.add(left, stretch="never")
        body.add(right, stretch="always")
        limit_panes(body)   # a divider never squeezes a pane below its controls

    @staticmethod
    def _table(parent, headings, widths):
        """A copyable table in a scroll area that asks for at most TABLE_ROOM: a table asks for the sum of its
        column widths, so the area scrolls sideways (and down) instead of widening the pane. Columns keep
        their widths (none stretch), so the table never asks again for more after a resize."""
        area = ScrollArea(parent, max_height=TABLE_ROOM[1], max_width=TABLE_ROOM[0])
        area.pack(side="top", fill="both", expand=True)
        table = ttk.Treeview(area.body, columns=headings, show="headings", height=TABLE_ROWS,
                             selectmode="extended")
        for heading in headings:
            table.heading(heading, text=heading)
            table.column(heading, width=widths.get(heading, NUMBER_WIDTH), minwidth=NUMBER_WIDTH, stretch=False)
        table.pack(side="left", fill="both", expand=True)
        copyable_table(table)
        # Ask for the table's room now: a page not yet shown gets no <Configure>, so its area would ask 1 x 1
        # until first shown and the window's smallest size would change then. Every table is wider and taller
        # than TABLE_ROOM (table_room_is_full), so this is what the area measures later too.
        area.canvas.configure(width=TABLE_ROOM[0], height=TABLE_ROOM[1])
        return table

    def refresh(self):
        """Look for game logs again (newest first), each with its mark,
        only those the Show choice asks for."""
        decisions = load_decisions(self.archive)
        wanted = self.show_choice.get()
        marked = [(p, DECISION_LABELS[decisions.get(session_of(p))]) for p in self.find()]
        if wanted == SHOW_ALL:   # games saved as records, whatever became of their log
            marked += [(p, RECORD_LABEL) for p in sorted(Path(self.games).glob("*.json"), reverse=True)]
        self.logs = [p for p, label in marked if wanted in (SHOW_ALL, label)]
        labels = self.labels = [f"{p.parent.name}/{p.name}  [{label}]" for p, label in marked
                                if wanted in (SHOW_ALL, label)]
        self.log_box.configure(values=labels)
        chosen = self._chosen_session()
        again = [i for i, p in enumerate(self.logs) if session_of(p) == chosen]
        self.log_choice.set(labels[again[0]] if again else labels[0] if labels else "")
        undecided = sum(1 for _, label in marked if label == DECISION_LABELS[None])
        self.status.set(f"{undecided} of {len(marked)} game log(s) undecided.")

    def _chosen_session(self):
        """The session of the log picked in the list (its mark may have changed)."""
        return self.log_choice.get().split("/")[0] if self.log_choice.get() else None

    def mark(self, decision):
        """Mark the chosen log keep / get rid of / undecided."""
        session = self._chosen_session()
        if not session:
            raise DataError("Pick a game log first.")
        if "[" + RECORD_LABEL + "]" in self.log_choice.get():
            raise DataError("A saved game has no keep / get rid of mark; those are for game logs.")
        set_decision(session, decision, self.archive)
        self.refresh()

    def delete_dropped(self):
        """Delete the saved copies of logs marked 'get rid of', after asking."""
        dropped = sorted(s for s, d in load_decisions(self.archive).items() if d == DROP)
        if not dropped:
            raise DataError("No game logs are marked 'get rid of'.")
        if not self.prompts.confirm(f"Delete the saved copies of {len(dropped)} game log(s) marked "
                                    "'get rid of'? This cannot be undone. The game's own logs are "
                                    "left alone."):
            return
        gone = delete_dropped(self.archive)
        self.refresh()
        self.status.set(f"Deleted {len(gone)} saved copy(ies). " + self.status.get())

    def _chosen_log(self):
        labels = self.labels
        if self.log_choice.get() not in labels:
            raise DataError("No game log found. Use \"Other file ...\" to pick one.")
        return still_there(self.logs[labels.index(self.log_choice.get())], self.archive)

    def read_chosen(self, background=True):
        self.refresh()   # a game played since the last look is in the list; the choice stays
        self.read_log(self._chosen_log(), background)

    def export_chosen(self, background=True):
        """Save an anonymous test copy of the chosen log (export_game); only a log
        picked from the list, not one opened with "Other file ...". A long log
        takes seconds, so it runs in the background."""
        path = self._chosen_log()
        self._offer_folder()
        self.status.set(f"Saving a test copy of {session_of(path)} ...")
        if not background:
            self._exported(*self._export_result(path))
            return
        in_background(self, lambda: self.export(path),
                      lambda value, error: self._exported(value, error))

    def _offer_folder(self):
        """The installed app cannot know where the project's inbox is: the first time, offer to pick the
        test-copy folder (nothing pre-filled). Declining keeps <data folder>/exports; asked only once."""
        if not self.folders.offer_due():
            return
        self.folders.mark_offered()
        if self.prompts.confirm("Test copies go to the exports folder inside your data folder. "
                                "Choose another folder for them now? (File > Choose test-copy folder... "
                                "does this any time.)"):
            folder = self.pick_folder()
            if folder:
                try:
                    self.folders.save_choice(folder)
                except DataError as problem:
                    self.prompts.error(str(problem))

    def convert_chosen(self, background=True):
        """Save a record of every game in the chosen log (game_record.convert_log): the game stays
        usable after the game deletes its log. A long log takes seconds, so it runs in the background."""
        path = self._chosen_log()
        if is_record(path):
            raise DataError("That is already a saved game record. Pick a game log.")
        self.status.set(f"Saving game records from {session_of(path)} ...")

        def work():
            return self.convert(path, self.games, cards=_cards())
        if not background:
            try:
                self._converted(work(), None)
            except DataError as problem:
                self._converted(None, problem)
            return
        in_background(self, work, lambda value, error: self._converted(value, error))

    def _converted(self, saved, problem):
        self.status.set("")
        if problem is not None:
            self.prompts.error(str(problem))
            return
        kept = sum(1 for s in saved if s.path is None)
        self.refresh()
        self.prompts.info(f"{len(saved)} game(s) read; {len(saved) - kept} record(s) saved in:\n{self.games}"
                          + (f"\n{kept} already held as much and were left as they were." if kept else ""))

    def _export_result(self, path):
        try:
            return self.export(path), None
        except DataError as problem:
            return None, problem

    def _exported(self, done, problem):
        self.status.set("")
        if problem is not None:
            self.prompts.error(str(problem))
            return
        self.prompts.info(f"Saved a test copy with player names replaced, in the folder:\n{done.path.parent}\n\n"
                          f"File: {done.path.name}")

    def _chosen_fight(self):
        """(game, fight number) of the turn chosen in the tree; None when no turn is chosen."""
        if self.read_path is None:
            raise DataError("Read a game log first.")
        chosen = self.tree.selection()
        if not chosen or "t" not in chosen[0]:
            return None
        g, t = map(int, chosen[0][1:].split("t"))
        turn = self.stories[g].turns[t]
        if not turn.combat_number:
            raise DataError("That turn has no fight. Pick a turn with a result.")
        return self.stories[g].number, turn.combat_number

    def watch_selected(self):
        """Open the battle viewer on the file last read, at the chosen turn's fight
        (the first-listed fight if no turn is chosen)."""
        first = self._chosen_fight()
        path, prompts, viewer = still_there(self.read_path, self.archive), self.prompts, self.viewer
        self.dialog(self, "Battle replay", lambda window, close: viewer(window, prompts, path, first))

    def order_selected(self):
        """Search the best order of your minions for the chosen turn's fight."""
        key = self._chosen_fight()
        if key is None:
            raise DataError("Pick a turn first.")
        path = still_there(self.read_path, self.archive)
        if not open_order_window(self, self.beside, self.orderer, self.prompts, path, key):
            raise DataError("A \"Best order\" window is already open. Close it first.")

    def read_other(self):
        path = self.prompts.open_file("Choose a Power.log")
        if path:
            self.read_log(Path(path))

    def read_log(self, path, background=True, then=None):
        """Read one log (in the background: a long log takes seconds). then(): called when the read ends,
        whether it worked or not (it replaces after_read)."""
        self.status.set(f"Reading {path} ...")
        self.read_path = path
        self._then = then
        if not background:
            self._done(*self.read(path))
            return
        in_background(self, lambda: self.read(path),
                      lambda value, error: self._done(*(value if error is None else (None, error))))

    def _done(self, stories, problem):
        then, self._then = self._then, None
        if problem is not None:
            self.status.set("")
            self.prompts.error(str(problem))
            if then:
                then()
            return
        self.stories = stories
        self.tree.delete(*self.tree.get_children())
        for g, story in enumerate(stories):
            game = self.tree.insert("", "end", iid=f"g{g}", text=story.title(), open=g == len(stories) - 1)
            for t, turn in enumerate(story.turns):
                self.tree.insert(game, "end", iid=f"g{g}t{t}", text=turn_summary(turn))
        self.status.set(f"{len(stories)} Battlegrounds game(s) in this log."
                        if stories else "No Battlegrounds games in this log.")
        self._show([])
        if then:
            then()
        elif self.after_read:
            self.after_read()

    def show_selected(self):
        chosen = self.tree.selection()
        if not chosen:
            self._show([])
            return
        if "t" not in chosen[0]:  # a game: its hero choice and turns
            self._show(describe_game(self.stories[int(chosen[0][1:])]))
            return
        g, t = map(int, chosen[0][1:].split("t"))
        if self.names is None:
            self.names = self.load_names()
        turns = self.stories[g].turns
        self._show(describe_turn(turns[t], self.names))
        if self.cards is None:
            self.cards = self.load_cards()
            self.powers = opponents.power_names(self.cards)
        self._fill(self.lobby, opponents.lobby_rows(turns, t, self.names, self.cards, self.powers))
        self._fill(self.refreshes, opponents.refresh_rows(turns[t]))
        self.lobby_note.set(opponents.lobby_note(turns[t]))

    @staticmethod
    def _fill(table, rows):
        table.delete(*table.get_children())
        for row in rows:
            table.insert("", "end", values=row)

    def _show(self, lines):
        """The Turn page's text; the tables are emptied (a game, or nothing, is chosen) until a turn fills them."""
        for table in (self.lobby, self.refreshes):
            self._fill(table, [])
        self.lobby_note.set("Pick a turn to see every player as its fight began.")
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "\n".join(lines))
        self.text.configure(state="disabled")

    def shown_text(self):
        """What the text pane shows (for tests)."""
        return self.text.get("1.0", "end").rstrip("\n")

    def table_rows(self, table):
        """A table's rows as lists of text (for tests)."""
        return [list(map(str, table.item(i, "values"))) for i in table.get_children()]
