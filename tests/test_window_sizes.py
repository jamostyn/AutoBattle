"""Windows never hide or overlap anything (the workspace rule): every window, dialog and pane, made as
small as the user can make it, on a pretend 1280 x 720 screen, has every control fully inside it, not
squeezed below what it asks for, and none overlapping another. Hidden windows (fully see-through, never
visible) so real sizes exist; the tests skip by themselves where Tk cannot start (a sandbox).

How each test would catch the old layout: a window with no smallest size (`minsize()` still 1 x 1) is made
that small here, so its controls are squeezed or cut and the check fails; a layout that asks for more than
the screen has its smallest size cut to the screen and fails the same way."""

import collections
import json
import os
import sys
import threading
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from unittest import mock

from autobattle import vocabulary as V
from autobattle.gui import app_shell, card_data_window, window_fit
from autobattle.gui.app import START_SIZE, build_app
from autobattle.gui.app_shell import AppShell, show_problems
from autobattle.gui.art_loader import ArtLoader
from autobattle.gui.battle_view import BattleViewer
from autobattle.gui.effect_editor import EffectEditor
from autobattle.gui.import_dialog import ImportDialog
from autobattle.gui.minion_editor import MinionEditor
from autobattle.gui.overlay import Overlay, cell_height
from autobattle.live_odds import OddsEntry, format_line
from autobattle.duos import DuosStats
from autobattle.simulate import Stats
from autobattle.gui.player_cards_tab import PlayerCardEditor
from autobattle.gui.replay_tab import ReplayTab
from autobattle.gui.types_editor import TypesEditor
from autobattle.gui.widgets import PAD, build_dialog
from autobattle.board_now import BoardNow, Seen
from autobattle.library import Library
from autobattle.models import Minion, PlayerCard
from autobattle.card_file import load_cards

from .helpers import FakePrompts, hidden_root, wait_until

SCREEN = (1280, 720)
TOLERANCE = 1   # pixels


def walk(widget):
    for child in widget.winfo_children():
        yield child
        if child.winfo_class() != "Toplevel":
            yield from walk(child)


def short(widget):
    """A short name for a message: its class and the last two parts of its path."""
    return f"{widget.winfo_class()} {'.'.join(str(widget).split('.')[-2:])}"


def layout_problems(top):
    """What is wrong with the shown window `top` right now: a control outside it, squeezed below the
    size it asks for, or overlapping a neighbour. [] when all is well."""
    top.update()
    if top.winfo_width() <= 1 or top.winfo_height() <= 1:
        # A window that was never really shown reports 1 x 1 and everything below would pass without measuring.
        return [f"never got a real size ({top.winfo_width()}x{top.winfo_height()}): nothing was measured"]
    problems = []
    left, above = top.winfo_rootx(), top.winfo_rooty()
    right, below = left + top.winfo_width(), above + top.winfo_height()
    def scrolled(widget):   # inside a scrolling canvas: may sit out of view on purpose
        parent = widget.winfo_parent()
        while parent not in ("", "."):
            owner = widget.nametowidget(parent)
            if owner.winfo_class() == "Canvas":
                return True
            parent = owner.winfo_parent()
        return False
    shown = [w for w in walk(top) if w.winfo_ismapped() and w.winfo_class() not in ("Menu", "Toplevel")
             and not scrolled(w)]
    if len(shown) < 3:
        problems.append(f"only {len(shown)} controls on show: nothing was measured")
    for widget in shown:
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        w, h = widget.winfo_width(), widget.winfo_height()
        name = short(widget)
        if x < left - TOLERANCE or y < above - TOLERANCE or x + w > right + TOLERANCE or y + h > below + TOLERANCE:
            problems.append(f"{name} sticks out")
        if w + TOLERANCE < widget.winfo_reqwidth() or h + TOLERANCE < widget.winfo_reqheight():
            problems.append(f"{name} {w}x{h} < {widget.winfo_reqwidth()}x{widget.winfo_reqheight()}")
    by_parent = {}
    for widget in shown:
        if widget.winfo_manager() in ("pack", "grid"):
            by_parent.setdefault(widget.winfo_parent(), []).append(widget)
    for siblings in by_parent.values():
        for i, a in enumerate(siblings):
            for b in siblings[i + 1:]:
                across = min(a.winfo_rootx() + a.winfo_width(), b.winfo_rootx() + b.winfo_width()) - \
                    max(a.winfo_rootx(), b.winfo_rootx())
                down = min(a.winfo_rooty() + a.winfo_height(), b.winfo_rooty() + b.winfo_height()) - \
                    max(a.winfo_rooty(), b.winfo_rooty())
                if across > TOLERANCE and down > TOLERANCE:
                    problems.append(f"{short(a)} overlaps {short(b)}")
    return problems


def notebooks(widget):
    """Every notebook, the outer ones first."""
    return sorted((w for w in walk(widget) if w.winfo_class() == "TNotebook"), key=lambda w: str(w).count("."))


def reveal(widget):
    """Select the page of each notebook that holds `widget`, so it is on show."""
    child = widget
    while child.winfo_toplevel() is not child:
        parent = child.nametowidget(child.winfo_parent())
        if parent.winfo_class() == "TNotebook":
            parent.select(child)
        child = parent


class SizeCase(unittest.TestCase):
    def setUp(self):
        self.root = hidden_root()
        patch = mock.patch.object(window_fit, "FORCED_SCREEN", SCREEN)
        patch.start()
        self.addCleanup(patch.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)
        self.library = Library.load(self.dir / "library.json")
        self.tops = []
        self.addCleanup(self.close_all)

    def close_all(self):
        for top in self.tops:
            if top.winfo_exists():
                top.destroy()

    def show(self, top):
        """Put the window on screen, see-through. Only on GitHub's test machines: on a person's own computer
        no test may show a window (the workspace rule "Never take over the screen")."""
        if not os.environ.get("GITHUB_ACTIONS"):
            raise unittest.SkipTest("shows a window: runs only on GitHub (GITHUB_ACTIONS)")
        top.attributes("-alpha", 0)
        top.deiconify()

    def window(self):
        top = tk.Toplevel(self.root)
        top.withdraw()
        self.tops.append(top)
        return top

    def dialog(self, make):
        top = build_dialog(self.root, "Test", make, hidden=True)
        self.tops.append(top)
        return top

    def show_smallest(self, top, label=""):
        """Show the window (see-through) at the smallest size the user can reach, and check it."""
        self.show(top)
        top.update()
        smallest = tuple(top.minsize())
        self.assertEqual(smallest, window_fit.smallest(top), f"{label}: the smallest size is not the content's")
        self.assertLessEqual(top.winfo_reqwidth(), SCREEN[0], f"{label}: asks for more than the screen is wide")
        self.assertLessEqual(top.winfo_reqheight(), SCREEN[1], f"{label}: asks for more than the screen is tall")
        top.geometry(f"{smallest[0]}x{smallest[1]}")
        top.update()
        self.assert_fits(top, label)

    def problems(self, top):
        return layout_problems(top)

    def assert_fits(self, top, label):
        """Fails with ONE short line naming this window and each finding (the CI log keeps one line)."""
        found = self.problems(top)
        if found:
            raise AssertionError(f"{label} [{top.winfo_width()}x{top.winfo_height()}]: {len(found)} problems: "
                                 + "; ".join(found[:5]))

    def sweep(self, top, label=""):
        """The window as it is, then every page of every notebook in it, one after the other."""
        self.assert_fits(top, label)
        for book in notebooks(top):
            reveal(book)
            for tab in book.tabs():
                book.select(tab)
                top.update()
                self.assert_fits(top, f"{label} / {book.tab(tab, 'text')}")


class MainWindowTests(SizeCase):
    def test_every_tab_and_the_bars_fit_at_the_smallest_size(self):
        # Catches: the old typed 1000 x 600 minimum (tabs wider than that were cut), a tab taller than the
        # screen (the Odds page asked for ~900), long texts growing the window instead of scrolling.
        top = self.window()
        notebook = build_app(top, self.library, FakePrompts(), builds_folder=self.dir,
                             replay_options={"logs": lambda: [], "games": self.dir},
                             tavern_options={"load": lambda: ([], {})})
        shell = AppShell(top, FakePrompts(), notebook, backend=object(), card_problems=["a problem"] * 60,
                         missing_text=lambda: "The card data is missing. " * 12, open_overlay=lambda *a, **k: None,
                         card_updates=mock.Mock())
        shell.say_card_data("Card data 1234 is ready. It is used the next time you open the app.")
        tabs = [notebook.nametowidget(name) for name in notebook.tabs()]
        tabs[2].extras_text.set("\n".join(f"Imported line {i}" for i in range(60)))
        tabs[4].tally_text.set("\n".join(f"Watched card {i}: in 3 refreshes" for i in range(60)))
        window_fit.fit_window(top, START_SIZE)
        self.show_smallest(top, "main window")
        self.sweep(top, "main window")
        nav = notebook.navigator   # Back and Forward: top left, above the tabs, in that order
        self.assertLess(nav.bar.winfo_rooty(), notebook.winfo_rooty())
        self.assertLess(nav.back_button.winfo_rootx(), nav.forward_button.winfo_rootx())
        self.assertLess(nav.forward_button.winfo_rootx(), nav.bar.winfo_rootx() + nav.bar.winfo_width() // 2)
        before = tuple(top.minsize())
        tabs[2].extras_text.set("\n".join(f"Another line {i}" for i in range(200)))
        top.update()
        window_fit.refit(top)
        self.assertEqual(tuple(top.minsize()), before)   # a longer text scrolls; the window does not grow

    def test_starting_size_is_cut_to_the_screen(self):
        # Catches: a typed starting size bigger than the screen.
        top = self.window()
        ttk.Label(top, text="x").pack()
        with mock.patch.object(top, "geometry") as geometry:   # the real screen of the test machine may be smaller
            window_fit.fit_window(top, (5000, 5000))
        geometry.assert_called_once_with(f"{SCREEN[0] - window_fit.SCREEN_MARGIN[0]}x"
                                         f"{SCREEN[1] - window_fit.SCREEN_MARGIN[1]}")

    def test_content_that_changes_makes_the_window_ask_for_more(self):
        # Catches: a smallest size measured once and never again.
        top = self.window()
        label = ttk.Label(top, text="short")
        label.pack()
        window_fit.fit_window(top)
        before = tuple(top.minsize())
        label.configure(text="a much longer text " * 6)
        top.update_idletasks()
        self.assertTrue(window_fit.refit(top))
        self.assertGreater(top.minsize()[0], before[0])

    def test_menus_group_like_with_like(self):
        # Catches: overlay entries mixed in among the folder entries.
        top = self.window()
        notebook = build_app(top, self.library, FakePrompts(), builds_folder=self.dir,
                             replay_options={"logs": lambda: [], "games": self.dir},
                             tavern_options={"load": lambda: ([], {})})
        shell = AppShell(top, FakePrompts(), notebook, backend=False)
        menu = shell.file_menu
        kinds = [menu.type(i) for i in range(menu.index("end") + 1)]
        labels = [menu.entrycget(i, "label") if kinds[i] != "separator" else "-" for i in range(len(kinds))]
        split = labels.index("-")
        self.assertEqual(labels[:split], ["Import card data from a folder...", app_shell.DATA_FOLDER_LABEL,
                                          app_shell.DATA_RESET, app_shell.TEST_COPY_LABEL, app_shell.TEST_COPY_RESET])
        self.assertEqual(labels[split + 1:], [app_shell.OPEN_OVERLAY, app_shell.AUTO_LABEL,
                                          app_shell.ORDER_LABEL])
        # The card-data updates show nowhere until they are set up; then one entry, which opens their window.
        other, updates = self.window(), mock.Mock()
        above = ttk.Frame(other)
        above.pack()
        shell = AppShell(other, FakePrompts(), above, backend=False, card_updates=updates)
        self.assertEqual(shell.file_menu.entrycget(1, "label"), card_data_window.MENU_LABEL)
        shell.file_menu.invoke(1)
        updates.open.assert_called_once_with()
        shell.say_card_data("Card data 2 is ready.")
        shell.add_card_problems(["a problem"])
        self.assertIn("Card data 2 is ready.", shell.status.cget("text"))
        self.assertIn("1 card data problem", shell.status.cget("text"))
        self.assertEqual([notebook.tab(t, "text") for t in notebook.tabs()],
                         ["Minions", "Player cards", "Warbands", "Battle", "Tavern", "Game versions", "Game replay"])


class DialogTests(SizeCase):
    def test_the_card_data_window_keeps_its_size_in_every_state(self):
        # Catches: buttons jumping or cut off when the state changes or a message is long.
        w = card_data_window
        updates = w.CardDataUpdates(self.root, lambda text: None, session=mock.Mock(), sync=mock.Mock(),
                                    background=lambda *_: None)
        views = [w.View(w.INVITED, (w.SIGN_IN, w.CLOSE)), w.View("One moment...", (w.CLOSE,), busy=True),
                 w.View(w.STEPS.format(minutes=15), (w.COPY, w.PAGE, w.CANCEL), "WWWW-WWWW"),
                 w.View("A very long message about what went wrong. " * 60, (w.CHECK, w.SIGN_OUT, w.CLOSE))]
        updates.view = views[0]
        top = self.dialog(lambda window, close: w.CardDataWindow(window, updates))
        content, = [c for c in top.winfo_children() if isinstance(c, w.CardDataWindow)]
        self.show(top)
        sizes = set()
        for view in views:
            updates.view = view
            content.show(view)
            top.update()
            sizes.add((top.winfo_reqwidth(), top.winfo_reqheight()))
            self.assert_fits(top, "card data updates")
            shown = [b for b in content.buttons if b.winfo_ismapped()]
            self.assertEqual([b.cget("text") for b in shown], list(view.buttons))
        self.assertEqual(len(sizes), 1, sizes)

    def test_the_small_dialogs(self):
        # Catches: dialogs that could be dragged smaller than their buttons and fields.
        library = self.library
        for kind in ("Beast", "Demon", "Dragon", "Mech", "Murloc", "Naga", "Pirate", "Quilboar", "Undead", "Elemental"):
            if kind not in library.types:
                library.add_type(kind)
        library.minions["Wide"] = Minion(
            name="Wide", tier=2, attack=2, health=2, types=["Beast"],
            effects=[{"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Wide", "count": 1}] * 5)
        library.player_cards["Card"] = PlayerCard(name="Card", kind=V.HERO_POWER, effects=[])
        make = {
            "types editor": lambda w, c: TypesEditor(w, library, FakePrompts(), on_close=c),
            "minion editor": lambda w, c: MinionEditor(w, library, FakePrompts(), library.minions["Wide"], on_close=c),
            "new minion": lambda w, c: MinionEditor(w, library, FakePrompts(), None, on_close=c),
            "player card": lambda w, c: PlayerCardEditor(w, library, FakePrompts(), library.player_cards["Card"], on_close=c),
            "import": lambda w, c: ImportDialog(w, library, FakePrompts(), on_close=c, logs=[],
                                                card_file=self.dir / "none.json", catalog_file=self.dir / "none2.json"),
        }
        for name, factory in make.items():
            with self.subTest(name):
                top = self.dialog(factory)
                self.show_smallest(top, name)

    def test_card_problems_window(self):
        # Catches: the Close button pushed out of a short window by the list.
        top = self.dialog(lambda w, c: show_problems_content(w, c, ["line %d" % i for i in range(300)]))
        self.show_smallest(top, "card problems")

    def test_effect_form_for_every_action_and_trigger(self):
        # Catches: the form ~800 tall with Add / Cancel off screen, row labels cut, drop-downs too narrow.
        editor = []
        top = self.dialog(lambda w, c: editor.append(EffectEditor(w, self.library, FakePrompts(), on_close=c)) or editor[0])
        form = editor[0]
        self.show_smallest(top, "effect form")
        for action, label in V.ACTIONS.items():
            form.action.set(label)
            form.show_details()
            self.refit_and_check(top, f"action {action}")
        form.action.set(V.ACTIONS[V.SUMMON])
        for trigger, label in form.triggers.items():
            form.trigger.set(label)
            form.show_details()
            self.refit_and_check(top, f"trigger {trigger}")

    def refit_and_check(self, top, label):
        top.update()
        window_fit.refit(top)
        top.update()
        top.geometry(f"{top.minsize()[0]}x{top.minsize()[1]}")
        self.assertLessEqual(top.winfo_reqheight(), SCREEN[1], label)
        self.assert_fits(top, label)


def show_problems_content(window, close, problems):
    """The card-problems window's content (app_shell.show_problems builds the dialog around it)."""
    made = []
    with mock.patch.object(app_shell, "open_dialog", lambda parent, title, content: made.append(content(window, close)) or window):
        show_problems(window, problems)
    return made[0]


class ReplayWindowTests(SizeCase):
    def make_tab(self, top):
        tab = ReplayTab(top, FakePrompts(), logs=lambda: [], games=self.dir, archive=self.dir)
        tab.pack(fill="both", expand=True)
        return tab

    def test_dividers_cannot_squeeze_a_pane_below_its_controls(self):
        # Catches: the old divider that dragged either pane to nothing.
        top = self.window()
        tab = self.make_tab(top)
        window_fit.fit_window(top, (900, 500))
        self.show(top)
        top.update()
        top.geometry(f"{top.minsize()[0]}x{top.minsize()[1]}")
        top.update()
        paned = tab.body
        for where in (0, 99999):
            paned.sash_place(0, where, 0)
            top.update()
            self.assert_fits(top, f"divider at {where}")
        top.geometry("1000x500")
        top.update()
        for where in (0, 99999):
            paned.sash_place(0, where, 0)
            top.update()
            self.assert_fits(top, f"divider at {where}, wide window")
            for pane in paned.panes():
                child = paned.nametowidget(pane)
                self.assertGreaterEqual(child.winfo_width() + TOLERANCE, child.winfo_reqwidth())

    def test_button_groups(self):
        # Catches: buttons on one row that act on different things (a chosen log, all logs, a turn).
        top = self.window()
        tab = self.make_tab(top)
        groups = {}
        for widget in walk(tab):
            if widget.winfo_class() == "TLabelframe":
                groups[widget.cget("text")] = sorted(b.cget("text") for b in walk(widget) if b.winfo_class() == "TButton")
        self.assertEqual(groups["Chosen game log"], sorted(["Read", "Keep", "Get rid of", "Undecided",
                                                            "Save a test copy", "Save game records"]))
        beside_tree = [b.cget("text") for b in walk(tab) if b.winfo_class() == "TButton"
                       and b.winfo_parent().startswith(self.tree_parent(tab))]
        self.assertEqual(beside_tree, ["Watch this fight", "Best order"])   # both act on the chosen turn

    @staticmethod
    def tree_parent(tab):
        return tab.tree.winfo_parent().rsplit(".", 1)[0]


class ViewerWindowTests(SizeCase):
    def test_battle_replay_window(self):
        # Catches: a replay window bigger than a small screen (fixed canvas, two tall lists beside it).
        from tests.test_battle_replay import TEXT_CARDS, fake_file
        path = fake_file(self.dir)
        card_file = self.dir / "cards.json"
        card_file.write_text(json.dumps(TEXT_CARDS))
        cards = load_cards(card_file)
        made = []

        def make(window, close):
            made.append(BattleViewer(window, FakePrompts(), path, first=(1, 2), load=lambda: (cards, {}),
                                     art=ArtLoader(self.dir / "art", fetch=lambda url: b"", threaded=False)))
            return made[0]
        top = self.dialog(make)
        viewer = made[0]
        self.show(top)   # shown like the real thing: a never-shown window froze here on macOS Tk 8.6
        counts = collections.Counter()   # a freeze here once left no trace: say which widgets keep resizing
        for widget in [top, *walk(top)]:
            widget.bind("<Configure>", lambda e: counts.update([f"{short(e.widget)} {e.width}x{e.height}"]), add="+")
        report = threading.Timer(90, lambda: print("CONFIGURE COUNTS", counts.most_common(6), file=sys.stderr))
        report.start()
        self.addCleanup(report.cancel)
        wait_until(top, lambda: viewer.recording is not None)
        viewer._show_art_note()   # the fake site gives no pictures: the missing-pictures row must fit too
        self.assertTrue(viewer.art_note.get() and viewer.art_row.winfo_manager())
        top.update()
        window_fit.refit(top)
        self.show_smallest(top, "battle replay")
        viewer.mode.set("simulate")
        viewer._mode_changed()
        self.refit_and_check(top, "simulate mode")
        viewer.destroy()

    def refit_and_check(self, top, label):
        top.update()
        window_fit.refit(top)
        top.geometry(f"{top.minsize()[0]}x{top.minsize()[1]}")
        top.update()
        self.assert_fits(top, label)


class SameArt:
    """Every card's picture is there at once, as large as the app draws it in the "Best order" window."""

    def __init__(self, master):
        self.picture = tk.PhotoImage(master=master, width=43, height=65)

    def image(self, *_, **__):
        return self.picture

    def collect(self, _master):
        return False

    def stop(self):
        pass


def drawing_problems(canvas, width, height):
    """What sticks out of a canvas's drawing area, lies over another text or picture, or crosses an outline.
    Dividing lines are left out: they run from edge to edge on purpose, and Tk's box around a line is 2 pixels larger than the line."""
    items = [(kind, canvas.bbox(i), canvas.itemcget(i, "text") if kind == "text" else kind)
             for i in canvas.find_all() if (kind := canvas.type(i)) != "line"]
    found = [f"outside 0..{width} x 0..{height}: {item}" for item in items
             if item[1][0] < -TOLERANCE or item[1][1] < -TOLERANCE
             or item[1][2] > width + TOLERANCE or item[1][3] > height + TOLERANCE]
    for i, (kind, a, one) in enumerate(items):
        for _, b, two in items[i + 1:]:
            across, down = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if across <= 2 or down <= 3:   # Tk's boxes have a pixel of room on each side
                continue
            inside = a[0] - TOLERANCE <= b[0] and a[1] - TOLERANCE <= b[1] and \
                b[2] <= a[2] + TOLERANCE and b[3] <= a[3] + TOLERANCE
            if kind != "rectangle" or not inside:   # an outline is drawn first, around its minion
                found.append(f"overlap: {one!r} {a}, {two!r} {b}")
    return found


class BestOrderTests(SizeCase):
    def test_best_order_window(self):
        # Catches: buttons or notes pushed out by the list, a table wider than a small screen, pictures cut.
        from autobattle.gui.best_order_window import BestOrderWindow
        from tests.test_best_order_window import FakeSearch, drawn
        made = []

        def make(window, close):
            made.append(BestOrderWindow(window, FakePrompts(), "file", (1, 9), close, search=FakeSearch,
                                        art=SameArt(window)))
            return made[0]
        top = self.dialog(make)
        window = made[0]
        self.show(top)
        window.search.go.set()
        wait_until(top, lambda: not window.running)
        self.assertTrue(drawn(window.list))
        top.update()
        window_fit.refit(top)
        self.show_smallest(top, "best order")
        found = drawing_problems(window.top, window.width, int(window.top.cget("height")))
        found += drawing_problems(window.list, window.width, int(window.list.cget("scrollregion").split()[3]))
        # One line per message: that is all tools/ci_status.py shows, and GitHub is the only place this runs.
        self.assertFalse(found, f"{len(found)} faults: {'; '.join(found[:4])}")
        missing = {"text", "image", "rectangle", "line"} - {window.list.type(i) for i in window.list.find_all()}
        self.assertFalse(missing, f"never drawn, so not checked: {sorted(missing)}")


LONGEST = OddsEntry(1, 1, "A Hero With Quite A Long Name", rough=["A long card name (approx)"] * 5, result="won", damage=15,
                    stats=Stats(runs=3000, wins_a=1111, ties=888, wins_b=1001, damage_a=16660, damage_b=15010))


class FakeOdds:
    entries = []

    def last_fight(self):
        return None

    def lines(self):
        return [format_line(LONGEST)] * 3


class OverlayWindowTests(SizeCase):
    def test_full_view_fits_the_screen_and_keeps_its_behaviour(self):
        # Catches: a full view ~800 tall plus a card picture below it, a long problem text without wrapping.
        top = self.window()
        cards = {}
        overlay = Overlay(top, FakePrompts(), find=lambda: [], start=False, cards=cards, art=None, odds=FakeOdds(),
                          detailed=True)
        seen = [Seen(f"A minion with a long name {i}", f"ID_{i}") for i in range(7)]
        overlay.board = BoardNow(in_game=True, warband=seen, tavern=seen, spells=seen[:1], opponent=seen,
                                 opponent_hero="A hero")
        overlay.problem = "The log file is locked by another program, " * 4
        overlay.render()
        overlay.show_details(seen[0])
        self.show(top)
        top.update()
        self.assertLessEqual(top.winfo_reqheight(), SCREEN[1] - window_fit.SCREEN_MARGIN[1])
        self.assertLessEqual(top.winfo_reqwidth(), SCREEN[0] - window_fit.SCREEN_MARGIN[0])
        self.assert_fits(top, "overlay full view")
        self.assertLessEqual(overlay.cell_height, 97)
        # dragging still moves it, the hovered card sits beside the lists, the menu has its groups
        x0, y0 = top.winfo_x(), top.winfo_y()
        overlay._drag_start(mock.Mock(x_root=10, y_root=10))
        overlay._drag_move(mock.Mock(x_root=60, y_root=70))
        top.update()
        self.assertEqual(top.geometry().split("+", 1)[1], f"{x0 + 50}+{y0 + 60}")
        self.assertGreater(overlay.details.winfo_rootx(), overlay.lists["warband"].winfo_rootx())
        menu = overlay.menu
        labels = [menu.entrycget(i, "label") if menu.type(i) != "separator" else "-" for i in range(menu.index("end") + 1)]
        self.assertEqual(labels, ["Hide details", "Copy text", "-", "Choose log file...", "Follow the newest log", "-",
                                  "See-through", "Close"])
        overlay.close()

    def test_best_order_in_the_overlay_never_changes_the_size_and_fits_the_screen(self):
        # Catches: the overlay jumping when the answer arrives, seven long names cut off, five rows of pictures
        # taller than a small screen.
        from autobattle.gui import auto_order
        from autobattle.best_order import Answer, BETTER, Card

        class Auto:
            state, answer = auto_order.WORKING, None

            def follow(self, *args, **options):
                pass

            def stop(self):
                pass
        top, auto = self.window(), Auto()
        overlay = Overlay(top, FakePrompts(), find=lambda: [], start=False, cards={}, art=None, odds=FakeOdds(),
                          best_order_on=lambda: True, auto_order=auto)
        overlay.render()
        self.show(top)
        top.update()
        working = (top.winfo_reqwidth(), top.winfo_reqheight())
        cards = [Card(f"A minion with a long name {i}", f"ID_{i}", 1, 1) for i in range(7)]
        auto.state, auto.answer = auto_order.DONE, Answer(BETTER, cards, (0, 3), "+100.00 pts win chance")
        overlay.render()
        top.update()
        self.assertEqual((top.winfo_reqwidth(), top.winfo_reqheight()), working)
        self.assert_fits(top, "overlay one line with the best order")
        overlay.toggle_details()
        top.update()
        self.assertLessEqual(top.winfo_reqheight(), SCREEN[1] - window_fit.SCREEN_MARGIN[1])
        self.assert_fits(top, "overlay full view with the best order")
        overlay.close()

    def test_the_one_line_view_keeps_its_size_while_the_numbers_change(self):
        # Catches: the overlay jumping wider and narrower over the game at each update of the odds.
        top, odds = self.window(), FakeOdds()
        overlay = Overlay(top, FakePrompts(), find=lambda: [], start=False, cards={}, art=None, odds=odds)
        self.show(top)
        for kind, stage in ((Stats, ""), (DuosStats, "fight start"), (DuosStats, "board in")):
            sizes = {}
            for wins, ties in ((None, 0), (0, 0), (1, 0), (1111, 888), (2666, 333), (3000, 0), (1000, 1000), (600, 1800)):
                stats = None if wins is None else kind(runs=3000, wins_a=wins, ties=ties, wins_b=3000 - wins - ties)
                odds.entries = [OddsEntry(1, 1, "H", stats=stats, duos=kind is DuosStats, refined=stage if stats else "")]
                overlay.render()
                top.update()
                sizes.setdefault((top.winfo_reqwidth(), top.winfo_reqheight()), overlay.compact_line())
            self.assertEqual(len(sizes), 1, sizes)
        from autobattle.gui.overlay import ORDER_TEXTS   # the "Best order" link's messages keep the width too
        for text in ORDER_TEXTS:
            overlay._say(text)
            top.update()
            sizes.setdefault((top.winfo_reqwidth(), top.winfo_reqheight()), text)
        self.assertEqual(len(sizes), 1, sizes)
        overlay.problem = "The log file is locked by another program, " * 4   # a long text still shows whole
        overlay.render()
        top.update()
        self.assertGreaterEqual(overlay.compact.winfo_height(), overlay.compact.winfo_reqheight())
        self.assert_fits(top, "overlay one-line view")
        overlay.close()

    def test_a_window_hanging_off_the_screen_is_moved_back(self):
        # Catches: the overlay growing past the screen edge when the hovered card appears.
        top = self.window()
        ttk.Label(top, text="x" * 40).pack()
        top.geometry("+1270+700")
        self.show(top)
        top.update()
        window_fit.nudge_onto_screen(top)
        top.update()
        self.assertLessEqual(top.winfo_x() + top.winfo_reqwidth(), SCREEN[0])
        self.assertLessEqual(top.winfo_y() + top.winfo_reqheight(), SCREEN[1])


class SizeRulesWithoutWindow(unittest.TestCase):
    """The arithmetic behind the sizes; needs no window, so it runs everywhere."""

    def test_a_drop_down_is_as_wide_as_its_longest_choice(self):
        # Catches: drop-downs fixed at 46 characters with choices up to ~100 long.
        longest = max(len(label) for targets in V.TARGETS.values() for label in targets.values())
        self.assertGreater(longest, 46)
        self.assertGreaterEqual(window_fit.label_width(["x" * longest]), longest)

    def test_picture_height_shrinks_on_a_short_screen(self):
        # Catches: four rows of full-size pictures on a screen too short for them.
        self.assertEqual(cell_height(1080), 97)
        self.assertLess(cell_height(720), 97)
        self.assertGreaterEqual(cell_height(480), 48)
        self.assertLessEqual(cell_height(768, 5), cell_height(768))

    def test_dialogs_are_built_through_the_one_sizing_helper(self):
        # Catches: a new dialog opened without a smallest size (the old open_dialog set none).
        import inspect
        from autobattle.gui import widgets
        self.assertIn("fit_window(", inspect.getsource(widgets.build_dialog))
        self.assertIn("build_dialog(", inspect.getsource(widgets.open_dialog))


if __name__ == "__main__":
    unittest.main()
