"""The overlay: a small see-through window that stays on top of the game. By default
it shows ONE line, the overall odds of the current / last fight ("Win 60.00% · Tie 10.00% · Loss 30.00%";
a Duos fight: the team's), as small as the text. Right-click (or Ctrl-click) > "Show details"
opens the full view, described next; "Hide details" goes back. The choice is not saved
(settings.py holds only the app's on / off switches).

The full view shows your warband, the tavern (minions and spell) and the last opponent's
warband, updated about once a second: each card as its whole card picture,
shrunk evenly (not cut), with its name under it; hovering one shows the whole card
and its rules text. Pictures are fetched in the background (art_loader.py)
and the text comes from the private card file; without either, names only.

The app opens it (`open_overlay`): by itself when Hearthstone starts (gui/app_shell.py,
hearthstone_watch.py) or from the File menu. It is a window of the one running app.
Drag it anywhere; right-click (or the ≡ button in the full view) has the menu.
What is shown comes from `board_now` and `live_odds` (no window); this file only draws it.
Under the status row, the last few combats' simulated odds, one line each, newest
first (the odds are worked out on a background thread, gui/odds_worker.py).
"""

import sys
import time
import tkinter as tk

from .. import compat, order_text
from ..board_now import BoardNow, board_now
from ..card_art import CARD
from ..card_effects import load_catalog, load_status, status_with_missing, usable_catalog
from ..card_file import load_cards, plain_text
from ..game_record import GameRecorder
from ..game_story import StoryReader
from ..importer import find_logs
from ..live import LogFollower
from ..live_odds import KEEP, WAITING, OddsBoard, compact_text, widest_compacts
from ..log_archive import GAMES_DIR, session_of
from ..models import DataError
from ..page_timing import OrderPictureTimer
from .copyable import put_on_clipboard
from . import app_identity, mac_focus
from .art_loader import ArtLoader
from types import SimpleNamespace

from .auto_order import AutoOrder, order_lines
from .best_order_window import BestOrderWindow, is_open as order_window_open, open_order_window
from .log_saver import LogSaver
from .odds_worker import OddsWorker
from .widgets import Prompts, open_beside
from .window_fit import nudge_onto_screen, screen_size

TICK_MS = 1000            # one look at the log a second
FRONT_CHECK_MS = 150      # how often the overlay looks whether one of the app's own windows is in front
HOLD_S = 0.5              # after a press on the overlay: no stepping aside (the press itself may make the app active)
PICTURE_CHECK_MS = 150    # while pictures are downloading: how often arrivals are looked for (drawn at once, not at the next tick)
DOWNLOADS = 3             # pictures downloaded at a time (a whole warband is asked for at once)
CATCH_UP_MS = 10          # while a log's backlog is being read: next piece almost at once
PIECE_BYTES = 4 << 20     # read per look: a small part of a second
NEW_LOG_TICKS = 10        # following the newest log: look for a newer one every ~10 s
SAVE_TICKS = 300          # save copies of the logs every ~5 minutes (and at start, switch, close)
ALPHAS = (1.0, 0.85, 0.7, 0.55)
DEFAULT_ALPHA = 0.85
EMPTY = "-"               # shown for an empty list
# The "Best order" click target under the odds: same text in every state; a click it can't
# act on says why in its place for a moment. Its texts are counted in the width the one-line view keeps.
ORDER_TEXT, NO_FIGHT_TEXT, ALREADY_OPEN_TEXT = "Best order, last fight", "No fight yet", "Already open"
ORDER_TEXTS = (ORDER_TEXT, NO_FIGHT_TEXT, ALREADY_OPEN_TEXT)
MESSAGE_MS = 3000
MENU_HAND_BACK_MS = 100   # after a menu closes: time for its chosen command to run before the game gets focus back
COLORS = {"bg": "#1e1e1e", "text": "#f0f0f0", "dim": "#9a9a9a", "tavern": "#f2d27a",
          "spell": "#9fd3ff", "opponent": "#ff9f8f"}
# Portable named fonts: Tk maps them to each system's own UI font.
TEXT_FONT, HEADING_FONT, NAME_FONT = "TkDefaultFont", "TkHeadingFont", "TkSmallCaptionFont"
ODDS_WIDTH = 7 * 72 - 16  # pixels: odds lines wrap here (the window's width less its padding)
MIN_WIDTH = 7 * 72        # pixels: a full warband of 7 cells; keeps the window from jumping
CELL_WIDTH = 68           # pixels: a name under a picture wraps at this width
CELL_HEIGHT = 97          # pixels: card pictures (256 x 388) drawn at a quarter size
LISTS = ("order", "warband", "tavern", "spells", "opponent")  # drawn top to bottom
DETAILS_WIDTH = 260       # pixels: wrap width of the hovered card's text (the card picture is 256 wide)
FULL_VIEW_EXTRA = 330     # pixels of the full view besides its four rows of pictures: odds lines, status, headings, names


ORDER_TEXT_ROOM = 30     # pixels kept under the best order's pictures in the one-line view (a "▲ extra effects" mark on two lines)


def ask_ahead(art, warband, draw):
    """Ask `art` (an ArtLoader) for the picture of every minion in `warband` (Seen entries); draw(seen) makes each
    one already saved (no window needed for the asking: tests use it headless with real ids)."""
    for seen in warband:
        if art.want(seen.card_id, CARD):
            draw(seen)


def cell_height(screen_height, rows=4):
    """Picture height in the full view: CELL_HEIGHT, or less on a screen too short for `rows` rows of it (five
    with the best order shown)."""
    room = (screen_height - 120 - FULL_VIEW_EXTRA) // rows
    return max(48, min(CELL_HEIGHT, room))
NO_CARD_FILE = ("No card text: the card file is missing. In the main window choose "
                "File > Import card data from a folder...")
NO_TEXT = "No rules text."


class Overlay:
    """The overlay's contents and its once-a-second loop, inside `window`.
    find: returns log paths, newest first (tests pass a fake).
    start: False in tests, which call tick() themselves."""

    def __init__(self, window, prompts, log_path=None, find=find_logs, start=True, cards=None, art=None,
                 saver=None, odds=None, odds_worker=None, detailed=False, games_dir=None, on_close=None,
                 on_problems=None, beside=open_beside, orderer=BestOrderWindow, best_order_on=None, auto_order=None,
                 order_timer=None, focus=None):
        """cards: card id -> CardInfo for the rules text ({} or None: no text).
        art: an ArtLoader for pictures (None: names only).
        saver: a LogSaver keeping copies of the game's logs (None: no copies).
        odds: a live_odds.OddsBoard whose lines are shown (None: no odds section).
        odds_worker: the OddsWorker the board submits to; closed with the overlay.
        detailed: start in the full view (default: only the odds line).
        on_close: called once when the overlay has closed (the app uses it to update its menu).
        on_problems: called on the window thread with new card-data lines (cards whose base stats in the
            log differ from the card file), for the app's Help > Card data problems list.
        games_dir: the folder where each finished game is saved as a record (game_record.py); None: none are.
        beside, orderer: open the "Best order" window for the last fight (tests swap both).
        best_order_on: returns whether the setting "show the best order in the overlay" is on (None: off); asked
            every look. auto_order: the AutoOrder doing the searching (tests pass a fake).
        order_timer: an OrderPictureTimer (default: lines in overlay-timing.log while running, none in tests).
        focus: keeps the game in front when the overlay is pressed (`mac_focus`; default: does nothing)."""
        self.beside, self.orderer = beside, orderer
        self.best_order_on, self.auto_order = best_order_on or (lambda: False), auto_order or AutoOrder()
        self.order_shown = False   # the best-order lines are drawn (and their room kept)
        self._message_job = None
        self.games_dir, self.recorder = games_dir, None
        self.detailed = detailed
        self.odds, self.odds_worker = odds, odds_worker
        self.saver = saver
        self.window = window
        self.prompts = prompts
        self.find = find
        self.cards = cards
        self.art = art
        self.hovered = None   # the Seen minion whose card is shown, or None
        self._rows = {which: [] for which in LISTS}  # labels, one per card
        self.follower = None
        self.follow_newest = log_path is None
        self.board = BoardNow()
        self.ticks = 0
        self.problem = ""
        self.alpha = DEFAULT_ALPHA
        self._job = self._picture_job = None
        self._live = start   # a running overlay (not a test calling tick() itself): arrivals are watched for
        self.order_timer = order_timer or (OrderPictureTimer() if start else OrderPictureTimer(write=lambda line: None))
        self.closed, self.on_close, self.on_problems = False, on_close, on_problems
        self._drag = (0, 0)
        self.focus = focus or mac_focus.NoFocus()
        self._menu_opens_window = False   # the menu's chosen command opened a window: the app keeps focus
        self.aside = False                # stepped aside (not on top) while one of the app's own windows is in front
        self._hold_until = 0.0            # while pressed / just after: never step aside (time.monotonic())
        self._front_job = None
        self._menu_job = None             # waiting to hand the focus back after a menu closed
        self.screen_height = screen_size(window)[1]
        self.cell_height = cell_height(self.screen_height)
        self._build()
        if log_path is not None:
            self.use_log(log_path, follow_newest=False)
        if start:
            self._job = window.after(0, self._loop)
            self._front_job = window.after(FRONT_CHECK_MS, self._front_loop)

    # ---- drawing ------------------------------------------------------
    def _build(self):
        outer = tk.Frame(self.window, bg=COLORS["bg"], padx=8, pady=6)
        outer.pack(fill="both", expand=True)
        # The default view: one line, in a box that keeps its width while the numbers change.
        self.compact_box = tk.Frame(outer, bg=COLORS["bg"])
        self.compact = self._label(self.compact_box, WAITING, COLORS["text"], TEXT_FONT)
        self.compact.config(wraplength=ODDS_WIDTH)   # a long problem text wraps instead of running off the screen
        self.compact.grid(row=0, column=0, sticky="nw")
        self._ruler = self._label(self.compact_box, "", COLORS["text"], TEXT_FONT)   # never shown: measures texts
        self._ruler.config(wraplength=ODDS_WIDTH)
        self.order_gain = self._label(self.compact_box, "", COLORS["dim"], TEXT_FONT)   # grid()ed only while the setting is on
        self.order_gain.config(wraplength=ODDS_WIDTH)
        self.order_row = tk.Frame(self.compact_box, bg=COLORS["bg"])   # the best order as card pictures, grid()ed with the setting
        self.order_strut = tk.Frame(self.order_row, bg=COLORS["bg"], width=1)   # keeps the row's height, so the window never jumps
        self.order_strut.pack(side="left")
        self.order_cells = []
        self.order_links = [self._order_link(self.compact_box)]
        self.order_links[0].grid(row=3, column=0, sticky="w", pady=(2, 0))
        self.compact_box.pack(anchor="w")
        self.full = tk.Frame(outer, bg=COLORS["bg"])  # the full view, shown only on request
        frame = tk.Frame(self.full, bg=COLORS["bg"])  # its lists; the hovered card sits beside them
        frame.pack(side="left", anchor="n")
        top = tk.Frame(frame, bg=COLORS["bg"])
        top.pack(fill="x")
        self.status = self._label(top, "", COLORS["dim"], TEXT_FONT)
        self.status.config(wraplength=ODDS_WIDTH - 60)   # a long problem text wraps (the × and ≡ stay beside it)
        self.status.pack(side="left")
        self.close_button = self._label(top, "×", COLORS["text"], HEADING_FONT)
        self.close_button.pack(side="right", padx=(6, 0))
        self._clickable(self.close_button, lambda _: (self.close(), self.focus.hand_back()))
        self.menu_button = self._label(top, "≡", COLORS["text"], HEADING_FONT)
        self.menu_button.pack(side="right")
        self._clickable(self.menu_button, self._show_menu)
        # Odds lines: one label each, made once; only the ones with text are shown.
        self.odds_labels = [self._label(frame, "", COLORS["dim"], TEXT_FONT) for _ in range(KEEP)]
        for label in self.odds_labels:
            label.config(wraplength=ODDS_WIDTH)
        self.order_links.append(self._order_link(frame))
        self.order_links[1].pack(anchor="w", pady=(2, 0))
        self.headings, self.lists = {}, {}
        for which, text, color in (("order", "Best order, last fight", "tavern"), ("warband", "Your warband", "text"), ("tavern", "Tavern", "tavern"),
                                   ("spells", "Tavern spell", "spell"), ("opponent", "Last opponent", "opponent")):
            self.headings[which] = self._label(frame, text, COLORS[color], HEADING_FONT)
            self.headings[which].pack(anchor="w", pady=(6, 0))
            self.lists[which] = tk.Frame(frame, bg=COLORS["bg"])
            self.lists[which].pack(anchor="w", fill="x")
        self.tavern_heading = self.headings["tavern"]
        self.headings["order"].pack_forget()   # the best order's row is there only while its setting is on
        self.lists["order"].pack_forget()
        tk.Frame(frame, bg=COLORS["bg"], width=MIN_WIDTH, height=1).pack()
        # The hovered card: shown beside the lists (not under them: the window would outgrow the screen)
        # only while the mouse is on a row.
        self.details = tk.Frame(self.full, bg=COLORS["bg"])
        self.details_image = tk.Label(self.details, bg=COLORS["bg"])
        self.details_image.pack(anchor="w")
        self.details_text = self._label(self.details, "", COLORS["text"], TEXT_FONT)
        self.details_text.config(wraplength=DETAILS_WIDTH)
        self.details_text.pack(anchor="w")
        self.menu = self._make_menu()
        self._set_view()
        for widget in (outer, self.compact_box, self.compact, self.full, frame, top, self.status, *frame.winfo_children(),
                       self.details):
            if widget not in (self.close_button, self.menu_button, *self.order_links):
                self._draggable(widget)
        self.window.bind("<Enter>", lambda _: self._note_front(), add="+")   # note the app in front before a press

    def _label(self, parent, text, color, font):
        return tk.Label(parent, text=text, fg=color, bg=COLORS["bg"], font=font, justify="left")

    def _order_link(self, parent):
        """The "Best order, last fight" click target: dim until there is a fight; right-click still gives the menu."""
        link = self._label(parent, ORDER_TEXT, COLORS["dim"], TEXT_FONT)
        link.config(cursor="hand2")
        self._clickable(link, lambda _: self.order_last())
        for button in compat.context_clicks():
            link.bind(button, self._show_menu)
        return link

    def order_last(self):
        """Open the "Best order" window for the newest fight in the log followed, beside the overlay. With no fight
        yet, or with such a window already open (one search at a time), the link says so for a moment instead."""
        key = self.odds.last_fight() if self.odds is not None else None
        if key is None or self.follower is None:
            return self._say(NO_FIGHT_TEXT)
        if not open_order_window(self.window, self.beside, self.orderer, self.prompts, self.follower.path, key):
            self._say(ALREADY_OPEN_TEXT)

    def _say(self, text):
        for link in self.order_links:
            self._set(link, text)
        if self._message_job is not None:
            self.window.after_cancel(self._message_job)
        self._message_job = self.window.after(MESSAGE_MS, self._unsay)

    def _unsay(self):
        self._message_job = None
        if self.window.winfo_exists():
            for link in self.order_links:
                self._set(link, ORDER_TEXT)

    def order_link_text(self):
        """What the "Best order" link says now (tests read the window through this)."""
        return self.order_links[0].cget("text")

    def _render_order_links(self):
        ready = self.odds is not None and self.odds.last_fight() is not None
        for link in self.order_links:
            if link.cget("fg") != COLORS["text" if ready else "dim"]:
                link.config(fg=COLORS["text" if ready else "dim"])

    def all_text(self):
        """Every text the overlay shows now, top to bottom (what "Copy text" copies)."""
        lines = []

        def walk(widget):
            for child in widget.winfo_children():
                if not child.winfo_ismapped():
                    continue
                if child.winfo_class() == "Label" and child is not self._ruler:
                    text = str(child.cget("text")).strip()
                    if text:
                        lines.append(text)
                walk(child)
        walk(self.window)
        return "\n".join(lines)

    def copy_text(self):
        put_on_clipboard(self.window, self.all_text())

    def _make_menu(self):
        menu = tk.Menu(self.window, tearoff=False)
        # Three groups: the view, the log it follows, the window itself.
        menu.add_command(label="Show details", command=self.toggle_details)
        menu.add_command(label="Copy text", command=self.copy_text)   # dragging moves the window: copy is here
        menu.add_separator()
        menu.add_command(label="Choose log file...", command=self.choose_log)
        menu.add_command(label="Follow the newest log", command=self.follow_newest_log)
        menu.add_separator()
        see_through = tk.Menu(menu, tearoff=False)
        for alpha in ALPHAS:
            see_through.add_command(label=f"{round(alpha * 100)}% visible",
                                    command=lambda a=alpha: self.set_alpha(a))
        menu.add_cascade(label="See-through", menu=see_through)
        menu.add_command(label="Close", command=self.close)
        return menu

    def toggle_details(self):
        """Switch between the one-line view and the full view."""
        self.detailed = not self.detailed
        self.hide_details()
        self._set_view()
        self.render()

    def _set_view(self):
        self.menu.entryconfigure(0, label="Hide details" if self.detailed else "Show details")
        if self.detailed:
            self.compact_box.pack_forget()
            self.full.pack(anchor="w")
            self._keep_on_screen()
        else:
            self.full.pack_forget()
            self.compact_box.pack(anchor="w")

    def _keep_on_screen(self):
        """The window sizes itself to its content: when the content grows (full view, hovered card),
        move it back so none of it hangs off the screen."""
        self.window.after_idle(lambda: nudge_onto_screen(self.window) if self.window.winfo_exists() else None)

    def _show_menu(self, event):
        self._menu_opens_window = False
        if self._menu_job is not None:   # a second menu right after the first: only the last one hands back
            self.window.after_cancel(self._menu_job)
            self._menu_job = None
        self._hold_until = float("inf")
        self.menu.tk_popup(event.x_root, event.y_root)
        self._hold_until = time.monotonic() + HOLD_S
        if self.closed:   # "Close" was chosen, and ran before the menu call returned (else: close())
            self.focus.hand_back()
        else:
            self._menu_job = self.window.after(MENU_HAND_BACK_MS, self._menu_closed)
        return "break"   # the app's own right-click Copy on labels (copyable.copy_everywhere) stays out

    def _menu_closed(self):
        self._menu_job = None
        if not self._menu_opens_window:
            self.focus.hand_back()
        self._menu_opens_window = False

    def _draggable(self, widget):
        widget.bind("<ButtonPress-1>", self._drag_start)
        widget.bind("<B1-Motion>", self._drag_move)
        widget.bind("<ButtonRelease-1>", lambda _: self._let_go(hand_back=True))   # after the drag: game in front
        # The menu comes only from a right-click (Button-3 on Windows and Tk 9 on a Mac, Button-2 on older
        # Tk on a Mac) or Ctrl-click; a plain left press only ever drags.
        for button in compat.context_clicks():
            widget.bind(button, self._show_menu)

    def _clickable(self, widget, action):
        """A small control (the menu and close marks, the order link) that sits where the overlay is grabbed:
        a left press that stays put and is let go acts (action(event)); one that moves drags the overlay."""
        state = {"moved": False, "at": (0, 0)}

        def press(event):
            state.update(moved=False, at=(event.x_root, event.y_root))
            self._drag_start(event)

        def move(event):
            if abs(event.x_root - state["at"][0]) > 3 or abs(event.y_root - state["at"][1]) > 3:
                state["moved"] = True   # a few pixels of wobble in a click is still a click
            if state["moved"]:
                self._drag_move(event)

        def release(event):
            self._let_go(hand_back=state["moved"])   # a drag: the game keeps focus; a click acts (may open a window)
            if not state["moved"]:
                action(event)
        widget.bind("<ButtonPress-1>", press)
        widget.bind("<B1-Motion>", move)
        widget.bind("<ButtonRelease-1>", release)

    def _let_go(self, hand_back):
        self._hold_until = time.monotonic() + HOLD_S
        if hand_back:
            self.focus.hand_back()

    def _drag_start(self, event):
        self._hold_until = float("inf")   # pressed: the app may become active, the overlay stays put
        self._drag = (event.x_root - self.window.winfo_x(), event.y_root - self.window.winfo_y())

    def _drag_move(self, event):
        self.window.geometry(f"+{event.x_root - self._drag[0]}+{event.y_root - self._drag[1]}")

    def _set(self, label, text):
        if label.cget("text") != text:  # only redraw what changed (no flicker)
            label.config(text=text)

    def compact_line(self):
        """The one line of the default view (tests read the window through this)."""
        return self.compact.cget("text")

    def _follow_order(self):
        """The best-order search for the newest fight (gui/auto_order.py): started, kept or stopped by the setting."""
        on = bool(self.best_order_on())
        key = self.odds.last_fight() if on and self.odds is not None else None
        game = getattr(getattr(self.follower, "reader", None), "games", None)   # the game being played now
        if key is not None and game is not None and key[0] != game:
            key = None   # the newest fight is from an earlier game: its best order is not shown in this one
        path = self.follower.path if self.follower is not None else None
        self.auto_order.follow(path, key, on, blocked=order_window_open())
        if on != self.order_shown:
            self.order_shown = on
            self.cell_height = cell_height(self.screen_height, 5 if on else 4)
            self._set_order_section()

    def _set_order_section(self):
        """Show or hide the best order's lines and cells. Off: nothing drawn, nothing reserved."""
        if self.order_shown:
            self.order_gain.grid(row=1, column=0, sticky="nw")
            self.order_strut.config(height=self.cell_height + ORDER_TEXT_ROOM)
            self.order_row.grid(row=2, column=0, sticky="nw")
            self.headings["order"].pack(anchor="w", pady=(6, 0), before=self.headings["warband"])
            self.lists["order"].pack(anchor="w", fill="x", before=self.headings["warband"])
        else:
            self.order_gain.grid_remove()
            self.order_row.grid_remove()
            self.headings["order"].pack_forget()
            self.lists["order"].pack_forget()
        self.compact_box.columnconfigure(0, minsize=0)   # the width is measured again
        self._keep_on_screen()

    def shown_order(self):
        """(the line, the text under each picture in the best order as drawn) in the one-line view (tests read the
        window through this)."""
        if not self.order_shown:
            return "", []
        return self.order_gain.cget("text"), [cell.cget("text") for cell in self.order_cells if cell.winfo_manager()]

    def _render_order_row(self, names, cards, marks):
        """The one-line view's best order: a row of small card pictures (the full view's size), the "moved" and
        "stronger" marks under the right ones. A name appears only while its picture has not arrived."""
        while len(self.order_cells) < len(names):
            cell = tk.Label(self.order_row, fg=COLORS["tavern"], bg=COLORS["bg"], font=NAME_FONT, compound="top",
                            wraplength=CELL_WIDTH, justify="center", padx=1)
            self._draggable(cell)
            self.order_cells.append(cell)
        shown = ready = 0
        for cell, (name, moves), card, copy in zip(self.order_cells, names, cards, marks):
            image = self._picture(SimpleNamespace(card_id=card.card_id), CARD, self.cell_height)
            ready += image is not None
            text = " ".join(part for part in ((order_text.MOVED_MARK.strip() if moves else ""), ("" if image else name)) if part)
            self._set(cell, "\n".join(part for part in (text, f"{order_text.COPY_MARK} {copy}" if copy else "") if part))
            if str(cell.cget("image")) != str(image or ""):
                cell.config(image=image or "")
            if not cell.winfo_manager():
                cell.pack(side="left", anchor="n")
            shown += 1
        for cell in self.order_cells[shown:]:
            cell.pack_forget()
        if shown:
            self.order_timer.shown(tuple(id(card) for card in cards), shown, ready)
        key = (shown, tuple(str(c.cget("image")) for c in self.order_cells[:shown]))
        if key != getattr(self, "_order_key", None):   # the row grew or a picture arrived: stay on the screen
            self._order_key = key
            self._keep_on_screen()

    def _render_order(self):
        line, names = order_lines(self.auto_order.state, self.auto_order.answer)
        answer = self.auto_order.answer
        marks = list(getattr(answer, "marks", ()) or ()) + [""] * len(names)    # one per minion, "" for none
        mark = order_text.COPY_MARK
        self._set(self.order_gain, line)
        self._render_order_row(names, answer.cards if names else [], marks)
        if self.detailed:
            self._set(self.headings["order"], line)
            self._fill("order", [SimpleNamespace(name=(order_text.MOVED_MARK if moves else "") + name
                                                 + (f"\n{mark} {copy}" if copy else ""), card_id=card.card_id)
                                 for (name, moves), card, copy in zip(names, answer.cards, marks)] if names else [],
                       COLORS["tavern"])

    def _ask_ahead(self):
        """With the best order on, your warband's pictures are asked for (and saved ones made at the cells' size) as
        soon as the minions are in the log, even in the one-line view: the order's row then has them the moment
        it shows, instead of starting the downloads only then. The full view draws them anyway."""
        if self.order_shown and not self.detailed and self.art is not None:
            ask_ahead(self.art, self.board.warband, lambda seen: self._picture(seen, CARD, self.cell_height))

    def render(self):
        self._follow_order()
        self._render_order_links()
        self._ask_ahead()
        if self.order_shown:
            self._render_order()
        if not self.detailed:  # only the odds line (and the best order): no other picture is fetched
            self._render_compact(self.odds.entries if self.odds else [])
            return
        board = self.board
        self._fill("warband", board.warband, COLORS["text"])
        self._set(self.tavern_heading, "Tavern (combat)" if board.in_combat else "Tavern")
        self._fill("tavern", board.tavern, COLORS["tavern"])
        self._fill("spells", board.spells, COLORS["spell"])
        who = "Opponent" if board.in_combat else "Last opponent"
        self._set(self.headings["opponent"], f"{who}: {board.opponent_hero}" if board.opponent_hero else who)
        self._fill("opponent", board.opponent, COLORS["opponent"])
        self._set(self.status, self.problem or self._status_text())
        self._render_odds()
        if self.hovered is not None:
            self.show_details(self.hovered)  # its picture may have just arrived

    def _compact_room(self, entries):
        """The width of the widest line the newest fight can show, as a label like the real one takes it: with its
        font's widest digit and the label's own edges, which a font's bare text width leaves out."""
        def width(text):
            self._ruler.config(text=text)
            return self._ruler.winfo_reqwidth()
        digit = max("0123456789", key=lambda d: width(d * 10))
        orders = [order_text.better_line(f"+{digit * 3}.{digit * 2} pts win chance"), order_text.IDLE, order_text.WORKING,
                  order_text.FAILED, order_text.ALREADY_BEST, order_text.NO_MATTER] if self.order_shown else []
        # Seven cells (pictures, or long names wrapped at CELL_WIDTH) take up to MIN_WIDTH, as in the full view: exactly
        # that room is kept while the setting is on, so the answer arriving never widens the window.
        names = [MIN_WIDTH] if self.order_shown else []
        return max([*map(width, [*widest_compacts(entries, digit), *ORDER_TEXTS, *orders]), *names])

    def _render_compact(self, entries):
        room = self._compact_room(entries)
        grew = self.problem and self.compact.cget("text") != self.problem
        if self.compact_box.columnconfigure(0)["minsize"] != room:
            self.compact_box.columnconfigure(0, minsize=room)
            grew = True
        self._set(self.compact, self.problem or compact_text(entries))
        if grew:   # only then: a window the person put half off the screen is not moved at every update
            self._keep_on_screen()

    def _render_odds(self):
        lines = self.odds.lines() if self.odds is not None else []
        for number, label in enumerate(self.odds_labels):
            if number < len(lines):
                self._set(label, lines[number])
                label.config(fg=COLORS["text"] if number == 0 else COLORS["dim"])
                if not label.winfo_manager():
                    label.pack(anchor="w", before=self.headings["warband"])
            elif label.winfo_manager():
                label.pack_forget()

    def shown_odds(self):
        """The odds lines as drawn, newest first (tests read the window through this)."""
        return [label.cget("text") for label in self.odds_labels if label.winfo_manager()]

    def _fill(self, which, seen, color):
        """One cell per card, left to right as on the board: its card
        picture (once fetched) with the name under it."""
        rows = self._rows[which]
        entries = seen or [None]  # None: the one "-" cell of an empty list
        while len(rows) < len(entries):
            row = tk.Label(self.lists[which], fg=color, bg=COLORS["bg"], font=NAME_FONT,
                           compound="top", wraplength=CELL_WIDTH, justify="center", padx=1)
            self._draggable(row)
            row.bind("<Enter>", lambda _, r=row: self.show_details(getattr(r, "seen", None)))
            row.bind("<Leave>", lambda _: self.hide_details())
            rows.append(row)
        for row, entry in zip(rows, entries):
            row.seen = entry
            self._set(row, self.name(entry) if entry else EMPTY)
            image = self._picture(entry, CARD, self.cell_height) if entry else None
            if str(row.cget("image")) != str(image or ""):
                row.config(image=image or "")
            if not row.winfo_manager():  # hidden cells are always the last ones: order holds
                row.pack(side="left", anchor="n")
        for row in rows[len(entries):]:
            row.seen = None
            row.pack_forget()

    def _picture(self, seen, kind, height=None):
        if self.art is None:
            return None
        return self.art.image(seen.card_id, kind, self.window, height)

    def name(self, seen):
        """The name to show: the log's, or the card file's when the log only
        gave the card id (common for tavern spells)."""
        if seen.name == seen.card_id and self.cards and seen.card_id in self.cards:
            return self.cards[seen.card_id].name
        return seen.name

    def shown(self, which):
        """Names in a list as drawn (tests read the window through this)."""
        return [row.cget("text") for row in self._rows[which] if row.winfo_manager() and row.seen]

    def card_text(self, seen):
        """The rules text the hover shows, from the card file."""
        if not self.cards:
            return NO_CARD_FILE
        info = self.cards.get(seen.card_id)
        return plain_text(info.text) if info and info.text else NO_TEXT

    def show_details(self, seen):
        if seen is None:
            return
        self.hovered = seen
        image = self._picture(seen, CARD)
        if str(self.details_image.cget("image")) != str(image or ""):
            self.details_image.config(image=image or "")
        # The card picture already shows the name; without it, the name heads the text.
        text = self.card_text(seen) if image else f"{self.name(seen)}\n{self.card_text(seen)}"
        self._set(self.details_text, text)
        if not self.details.winfo_manager():
            self.details.pack(side="left", anchor="n", padx=(8, 0))
            self._keep_on_screen()

    def hide_details(self):
        self.hovered = None
        self.details.pack_forget()

    def _status_text(self):
        if self.follower is None:
            return "No game log found: right-click > Choose log file"
        if self.follower.behind:
            done = 1 - self.follower.behind / max(self.follower.size, 1)
            return f"Reading log... {round(done * 100)}%"
        if not self.board.in_game:
            return "Waiting for a Battlegrounds game"
        return "Combat" if self.board.in_combat else "Recruit"

    # ---- following the log --------------------------------------------
    def _record_games(self, final=False):
        """Save the games the log has finished (game_record.GameRecorder); `final`: the log is closing."""
        if self.recorder is None or self.follower is None:
            return
        self.recorder.update(self.follower.reader, final=final)
        if self.recorder.problem:
            self.problem = self.recorder.problem

    def use_log(self, path, follow_newest):
        self._record_games(final=True)   # the log followed so far ends here
        self.follower = LogFollower(path, StoryReader)  # StoryReader also tells each fight's result
        if self.games_dir is not None:
            self.recorder = GameRecorder(session_of(path), self.games_dir, getattr(self.odds, "cards", None),
                                         getattr(self.odds, "history", None))
        if self.odds is not None:
            self.odds.reset()
        self.follow_newest = follow_newest
        self.board = BoardNow()
        self.problem = ""

    def choose_log(self):
        self._menu_opens_window = True
        path = self.prompts.open_file("Choose the game's Power.log")
        if path:
            self.use_log(path, follow_newest=False)
            self.render()

    def follow_newest_log(self):
        self.follow_newest = True
        self.ticks = 0  # look for the newest log on the next tick

    def _look_for_newer_log(self):
        """Switch to the newest log (the game starts a new folder each session)."""
        logs = self.find()
        if logs and (self.follower is None or logs[0] != self.follower.path):
            self.use_log(logs[0], follow_newest=True)
            if self.saver is not None:
                self.saver.save()  # a new session began: save the last one's log now

    def tick(self):
        """One look at the log. Returns ms until the next look."""
        if self.follow_newest and self.ticks % NEW_LOG_TICKS == 0 and not self._catching_up():
            self._look_for_newer_log()
        if self.saver is not None and self.ticks % SAVE_TICKS == 0:
            self.saver.save()
        self.ticks += 1
        if self.art is not None:
            self.art.collect(self.window)  # pictures fetched since the last tick
        if self.follower is not None:
            try:
                new = self.follower.poll(max_bytes=PIECE_BYTES)
                if self.odds is not None:
                    self.odds.update(new, self.follower.reader, self.follower.behind)
                    notes = self.odds.new_notes()
                    if notes and self.on_problems is not None:
                        self.on_problems(notes)
                self._record_games()
                self.board = board_now(self.follower.reader, self.board)
                self.problem = ""
            except DataError as err:  # e.g. the file is locked: say so, try again next tick
                self.problem = str(err)
        self.render()
        self._watch_pictures()
        return CATCH_UP_MS if self._catching_up() else TICK_MS

    def _watch_pictures(self):
        """While pictures are downloading, look for arrivals every PICTURE_CHECK_MS and redraw when one came."""
        if self._live and not self.closed and self.art is not None and self.art.pending and self._picture_job is None:
            self._picture_job = self.window.after(PICTURE_CHECK_MS, self._pictures_arrived)

    def _pictures_arrived(self):
        self._picture_job = None
        if self.closed:
            return
        if self.art.collect(self.window):
            self.render()
        self._watch_pictures()

    def _catching_up(self):
        return self.follower is not None and self.follower.behind > 0

    def _front_loop(self):
        self.step_aside_check()
        self._front_job = self.window.after(FRONT_CHECK_MS, self._front_loop)

    def _held(self):
        """Pressed, a menu open, or just let go: the app may be active only because of that."""
        return time.monotonic() < self._hold_until

    def _note_front(self):
        """Note which app is in front, to hand the focus back to after a press. Not while held: a look then finds
        this app active (the press did that) and would forget the game."""
        if not self._held():
            self.focus.look()

    def step_aside_check(self):
        """While one of the app's own windows (main window, dialogs) is the active one, the overlay is not on top
        and goes below them, so it never covers the app; once anything else (the game) is in front it is on top
        again. A window opened from the overlay ("Best order") moves with it, so the two stay on top together.
        Only changes are applied; nothing here raises, focuses or activates a window."""
        if self._held():
            return
        aside = self._app_window_in_front()
        if aside == self.aside:
            return
        self.aside = aside
        self.window.attributes("-topmost", not aside)
        if compat.IS_WIN:   # Tk may make the outer window anew for that, without this style; setting it twice is harmless
            _no_activate_on_windows(self.window)
        if aside:
            self.window.lower()

    def _app_window_in_front(self):
        """True when the keyboard is in one of this app's windows other than the overlay (which never takes it)
        and the windows opened from it (lowering the overlay would take them along, behind the game)."""
        try:
            widget = self.window.focus_get()
        except KeyError:   # a Tk window tkinter doesn't know (a popped-up menu's copy): the app's own
            return True
        return widget is not None and not f"{widget.winfo_toplevel()}.".startswith(f"{self.window}.")

    def _loop(self):
        self._note_front()
        self._job = self.window.after(self.tick(), self._loop)

    # ---- window -------------------------------------------------------
    def set_alpha(self, alpha):
        self.alpha = alpha
        self.window.attributes("-alpha", alpha)

    @property
    def is_open(self):
        return not self.closed and bool(self.window.winfo_exists())

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.auto_order.stop()
        if self._message_job is not None:
            self.window.after_cancel(self._message_job)
            self._message_job = None
        after_menu = self._menu_job is not None   # "Close" ran after the menu call returned: its hand-back is still due
        for job in (self._job, self._picture_job, self._front_job, self._menu_job):
            if job is not None:
                self.window.after_cancel(job)
        self._job = self._picture_job = self._front_job = self._menu_job = None
        if self.art is not None:
            self.art.stop()
        if self.odds_worker is not None:
            self.odds_worker.close()
        self._record_games(final=True)
        if self.saver is not None:
            self.saver.save()  # a background copy; finished next time if cut short
        self.window.destroy()
        if after_menu:
            self.focus.hand_back()
        if self.on_close is not None:
            self.on_close()


def float_window(window, alpha=DEFAULT_ALPHA):
    """Make `window` a borderless, see-through window that stays on top and
    does not take focus from the game. Each system needs its own way; a way
    that fails is skipped (the overlay still works, maybe with a frame or
    taking focus when clicked)."""
    if compat.IS_MAC:
        try:
            # A borderless "help" window that never takes the keyboard. A press on it still makes the app
            # active (and its main window come forward): `mac_focus` hands the focus back to the game.
            window.tk.call("::tk::unsupported::MacWindowStyle", "style", window._w, "help", "noActivates")
        except tk.TclError:
            window.overrideredirect(True)
    else:
        window.overrideredirect(True)
    window.attributes("-topmost", True)
    window.attributes("-alpha", alpha)
    if compat.IS_WIN:
        _no_activate_on_windows(window)


def _no_activate_on_windows(window):
    """Windows only: clicks on the overlay do not take focus from the game,
    and it gets no taskbar button. Untested on a Windows computer."""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x00000080
        window.update_idletasks()
        handle = user32.GetParent(window.winfo_id())  # the frame Tk wraps around the window
        style = user32.GetWindowLongW(handle, GWL_EXSTYLE)
        user32.SetWindowLongW(handle, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except (AttributeError, OSError):
        pass  # not fatal: the overlay may take focus when clicked


def open_overlay(parent, log_path=None, on_close=None, on_problems=None, best_order_on=None):
    """Open the overlay as a window of the running app (`parent`: the main window). Returns the
    Overlay; its `is_open` says whether it is still there. best_order_on: Overlay's (the setting)."""
    window = tk.Toplevel(parent)
    title = app_identity.APP_NAME + " — Overlay"
    app_identity.set_icon(window, title)
    float_window(window)   # before the window is first shown: the Mac style only applies to an unshown window
    try:
        cards = load_cards()
    except DataError as err:  # a broken card file: names and pictures still work
        print(err, file=sys.stderr)
        cards = {}
    try:
        catalog, unusable = usable_catalog(cards, load_catalog())   # card data newer than the app
        status = status_with_missing(load_status(), unusable)
    except DataError as err:  # without the effect catalog the odds are plainer, still shown
        print(err, file=sys.stderr)
        catalog, status = {}, {}
    worker = OddsWorker(cards, catalog)
    return Overlay(window, Prompts(window), log_path=log_path, cards=cards, art=ArtLoader(workers=DOWNLOADS),
                   saver=LogSaver(), odds=OddsBoard(cards, catalog, worker.submit, status), odds_worker=worker,
                   games_dir=GAMES_DIR, on_close=on_close, on_problems=on_problems, best_order_on=best_order_on,
                   focus=mac_focus.for_overlay(title))
