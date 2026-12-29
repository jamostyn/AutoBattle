"""The overlay: what is on your warband and in the tavern right now, read from a
made-up log (game's line format, invented card ids and names), and the overlay
window drawing it inside the shared hidden window. Card pictures use a fake
fetcher and hand-made PNGs: no network."""

import io
import json
from datetime import datetime
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest import mock
import urllib.error
from pathlib import Path

from autobattle import card_art
from autobattle.board_now import BoardNow, Seen, board_now
from autobattle.card_art import CARD, SOURCES, art_path, cached, fetch_art
from autobattle.card_file import CardInfo
from autobattle.game_log import LogReader
from autobattle.gui import art_loader
from autobattle.gui.art_loader import MAX_HEIGHT, ArtLoader
from autobattle.gui.log_saver import LogSaver
from autobattle.gui import window_fit
from autobattle.gui.overlay import CELL_HEIGHT, NEW_LOG_TICKS, NO_CARD_FILE, TICK_MS, Overlay
from autobattle.live import LogFollower
from autobattle.live_odds import OddsBoard, OddsEntry
from autobattle.simulate import Stats
from autobattle.models import DataError
from tests.helpers import FakePrompts, FreedOn, hidden_root, png
from tests.test_import import P, SHADOW, entity

ME, INNKEEPER = 7, 15


def named(entity_id, card, name, player):
    """A PowerTaskList line naming a card: the only place these test cards get a name."""
    return (f"{SHADOW}    FULL_ENTITY - Updating [entityName={name} id={entity_id} zone=PLAY "
            f"zonePos=1 cardId={card} player={player}] CardID={card}")


def zone(entity_id, value):
    return f"{P}TAG_CHANGE Entity={entity_id} tag=ZONE value={value} "


def view(value):
    return f"{P}TAG_CHANGE Entity=GameEntity tag=BOARD_VISUAL_STATE value={value} "


def recruit_log(game_type="GT_BATTLEGROUNDS"):
    """You have two minions in play (listed right one first), one in hand and an
    enchantment; the tavern has two minions, one never named in the log."""
    return [
        f"D 00:00:00.0000000 GameState.DebugPrintGame() - GameType={game_type}",
        f"{P}CREATE_GAME",
        f"{P}    Player EntityID=2 PlayerID={ME} GameAccountId=[hi=123 lo=4]",
        f"{P}    Player EntityID=3 PlayerID={INNKEEPER} GameAccountId=[hi=0 lo=0]",
        view(1),
        *entity(20, "FAKE_A", CONTROLLER=ME, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=2),
        *entity(21, "FAKE_B", CONTROLLER=ME, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1),
        *entity(22, "FAKE_C", CONTROLLER=ME, CARDTYPE="MINION", ZONE="HAND", ZONE_POSITION=1),
        *entity(23, "FAKE_E", CONTROLLER=ME, CARDTYPE="ENCHANTMENT", ZONE="PLAY", ATTACHED=20),
        *entity(30, "FAKE_S1", CONTROLLER=INNKEEPER, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1),
        *entity(31, "FAKE_S2", CONTROLLER=INNKEEPER, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=2),
        named(20, "FAKE_A", "Made Up Alpha", ME),
        named(21, "FAKE_B", "Made Up Beta", ME),
        named(22, "FAKE_C", "Made Up In Hand", ME),
        named(30, "FAKE_S1", "Made Up Shop One", INNKEEPER),
        # The tavern's spell; a spell of yours being cast is not the tavern's.
        *entity(33, "FAKE_SP", CONTROLLER=INNKEEPER, CARDTYPE="BATTLEGROUND_SPELL", ZONE="PLAY", ZONE_POSITION=1),
        *entity(34, "FAKE_SP2", CONTROLLER=ME, CARDTYPE="BATTLEGROUND_SPELL", ZONE="PLAY", ZONE_POSITION=2),
    ]


def refresh_lines():
    """The tavern is refreshed: both old minions leave, one new one comes."""
    return [zone(30, "SETASIDE"), zone(31, "SETASIDE"),
            *entity(32, "FAKE_S3", CONTROLLER=INNKEEPER, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1),
            named(32, "FAKE_S3", "Made Up Shop Three", INNKEEPER)]


def combat_lines():
    """Combat: the shop leaves, the opponent's board is made under the same
    player, and your copy of Beta dies in the fight."""
    return [view(2), zone(30, "SETASIDE"), zone(31, "SETASIDE"), zone(33, "SETASIDE"),
            *entity(41, "FAKE_HERO", CONTROLLER=INNKEEPER, CARDTYPE="HERO", ZONE="PLAY"),
            named(41, "FAKE_HERO", "Made Up Foe", INNKEEPER),
            *entity(40, "FAKE_O", CONTROLLER=INNKEEPER, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1),
            f"{P}BLOCK_START BlockType=TRIGGER Entity=GameEntity EffectCardId=x",  # the fight's first action
            zone(21, "GRAVEYARD")]


def names(seen):
    return [s.name for s in seen]


def read(lines):
    reader = LogReader()
    for line in lines:
        reader.feed(line + "\n")
    return reader


class BoardNowTests(unittest.TestCase):
    def test_recruit_board_and_tavern_in_order(self):
        # Catches: sorting by entity id instead of board position, showing
        # hand minions or enchantments, mixing up whose minions are whose.
        board = board_now(read(recruit_log()))
        self.assertTrue(board.in_game)
        self.assertFalse(board.in_combat)
        self.assertEqual(names(board.warband), ["Made Up Beta", "Made Up Alpha"])
        self.assertEqual(board.tavern, [Seen("Made Up Shop One", "FAKE_S1"), Seen("FAKE_S2", "FAKE_S2")])

    def test_names_come_from_powertasklist_lines(self):
        # Catches: reading names only from GameState lines (a new shop minion
        # then shows its card id for seconds).
        reader = read(recruit_log())
        self.assertEqual(reader.card_names.get("FAKE_S1"), "Made Up Shop One")

    def test_refresh_replaces_the_tavern(self):
        # Catches: keeping minions that left the tavern's zone.
        board = board_now(read(recruit_log() + refresh_lines()))
        self.assertEqual(names(board.tavern), ["Made Up Shop Three"])
        self.assertEqual(names(board.warband), ["Made Up Beta", "Made Up Alpha"])

    def test_combat_hides_tavern_and_keeps_the_board_from_before(self):
        # Catches: listing the opponent's board as the tavern, and showing
        # the fight's copies dying instead of your real warband.
        lines = recruit_log()
        before = board_now(read(lines))
        board = board_now(read(lines + combat_lines()), before)
        self.assertTrue(board.in_combat)
        self.assertEqual(board.tavern, [])
        self.assertEqual(names(board.warband), ["Made Up Beta", "Made Up Alpha"])
        # Without the board from before, the fight's copies are all there is.
        self.assertEqual(names(board_now(read(lines + combat_lines())).warband), ["Made Up Alpha"])

    def test_tavern_spell_and_opponent(self):
        # Catches: no tavern spell, your own spell shown as the tavern's, the
        # opponent's board missing, read before the fight's boards were
        # built, or forgotten once the fight ends.
        lines = recruit_log()
        before = board_now(read(lines))
        self.assertEqual(before.spells, [Seen("FAKE_SP", "FAKE_SP")])
        self.assertEqual((before.opponent, before.opponent_hero), ([], ""))
        early = board_now(read(lines + combat_lines()[:2]), before)  # boards not built yet
        self.assertEqual((early.opponent, early.spells), ([], []))
        fight = board_now(read(lines + combat_lines()), early)
        self.assertEqual((names(fight.opponent), fight.opponent_hero), (["FAKE_O"], "Made Up Foe"))
        after = board_now(read(lines + combat_lines() + [view(1)]), fight)
        self.assertFalse(after.in_combat)
        self.assertEqual((names(after.opponent), after.opponent_hero), (["FAKE_O"], "Made Up Foe"))
        # The next fight shows the next opponent, not the first one.
        second = [zone(40, "SETASIDE"), zone(41, "SETASIDE"), view(2),  # the first opponent leaves
                  *entity(51, "FAKE_HERO2", CONTROLLER=INNKEEPER, CARDTYPE="HERO", ZONE="PLAY"),
                  named(51, "FAKE_HERO2", "Made Up Second", INNKEEPER),
                  *entity(50, "FAKE_O2", CONTROLLER=INNKEEPER, CARDTYPE="MINION", ZONE="PLAY", ZONE_POSITION=1),
                  f"{P}BLOCK_START BlockType=TRIGGER Entity=GameEntity EffectCardId=x"]
        later = board_now(read(lines + combat_lines() + [view(1)] + second), after)
        self.assertEqual((names(later.opponent), later.opponent_hero), (["FAKE_O2"], "Made Up Second"))

    def test_other_game_modes_show_nothing(self):
        # Catches: showing a constructed game's board as a warband.
        self.assertEqual(board_now(read(recruit_log("GT_RANKED"))), BoardNow())


class FollowerPieceTests(unittest.TestCase):
    def test_reading_in_small_pieces_gives_the_same_board(self):
        # Catches: losing or doubling a line cut between two reads of max_bytes.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "Power.log"
        path.write_text("\n".join(recruit_log()) + "\n")
        follower = LogFollower(path)
        follower.poll(max_bytes=7)
        self.assertGreater(follower.behind, 0)
        while follower.behind:
            follower.poll(max_bytes=7)
        self.assertEqual(board_now(follower.reader), board_now(read(recruit_log())))


class OverlayPressTests(unittest.TestCase):
    """No window: what mouse presses on the overlay do (the real Overlay methods, stand-in widget and window)."""

    class Widget:
        def __init__(self):
            self.bound = {}

        def bind(self, sequence, function, add=None):
            self.bound[sequence] = function

    class Window:
        """Answers only what a drag needs; any other call (focus, lift, grab, ...) is written down."""

        def __init__(self, shown):
            self.shown, self.other = shown, []

        def winfo_x(self):
            return 100

        winfo_y = winfo_x

        def geometry(self, text):
            self.shown.append(text)

        def __getattr__(self, name):
            self.other.append(name)
            return lambda *args, **options: None

    def overlay(self):
        from types import SimpleNamespace
        shown = []
        focus = SimpleNamespace(look=lambda: shown.append("look"), hand_back=lambda: shown.append("hand back"))
        shell = SimpleNamespace(window=self.Window(shown), _drag=(0, 0), focus=focus, _hold_until=0.0,
                                _show_menu=lambda event: shown.append("menu"))
        for name in ("_drag_start", "_drag_move", "_clickable", "_draggable", "_let_go", "_held", "_note_front"):
            setattr(shell, name, getattr(Overlay, name).__get__(shell))
        return shell, shown

    @staticmethod
    def at(x, y):
        from types import SimpleNamespace
        return SimpleNamespace(x_root=x, y_root=y)

    def test_only_a_right_click_opens_the_menu_and_a_left_press_only_drags(self):
        # Catches: dragging the overlay bringing up its menu: a left
        # press on the menu mark, where the overlay is grabbed, opened the menu at once.
        from autobattle import compat
        for mac in (True, False):
            with mock.patch.object(compat, "IS_MAC", mac):
                shell, shown = self.overlay()
                widget = self.Widget()
                shell._draggable(widget)
                self.assertEqual({s for s in widget.bound if "Button" in s and "Motion" not in s}
                                 - {"<ButtonPress-1>", "<ButtonRelease-1>"}, set(compat.context_clicks()))
                self.assertNotIn("menu", shown)

    def test_a_press_drag_or_click_moves_only_the_overlay_and_gives_the_game_its_focus_back(self):
        # Catches: dragging the overlay bringing the app's main window forward: a press
        # makes the app active on a Mac; the drag must call nothing that raises or focuses a window
        # (focus, lift, grab) and must hand the focus back at the end; a click on a mark acts instead.
        shell, shown = self.overlay()
        area = self.Widget()
        shell._draggable(area)
        shell._note_front()                                           # once a second, and as the pointer enters
        area.bound["<ButtonPress-1>"](self.at(500, 300))
        area.bound["<B1-Motion>"](self.at(540, 330))
        shell._note_front()                                           # a long drag: a look now would forget the game
        area.bound["<ButtonRelease-1>"](self.at(540, 330))
        self.assertEqual(shown, ["look", "+140+130", "hand back"])
        shown.clear()
        mark = self.Widget()
        shell._clickable(mark, lambda event: shown.append("clicked"))
        mark.bound["<ButtonPress-1>"](self.at(500, 300))
        self.assertEqual(shown, [])                                   # nothing at the press
        mark.bound["<B1-Motion>"](self.at(502, 301))                   # wobble: still a click
        mark.bound["<ButtonRelease-1>"](self.at(502, 301))
        self.assertEqual(shown, ["clicked"])                          # a click may open a window: no hand back
        shown.clear()
        mark.bound["<ButtonPress-1>"](self.at(500, 300))
        mark.bound["<B1-Motion>"](self.at(540, 330))
        mark.bound["<ButtonRelease-1>"](self.at(540, 330))
        self.assertEqual(shown, ["+140+130", "hand back"])             # moved, no click
        self.assertEqual(shell.window.other, [])

    def test_the_menu_gives_the_game_its_focus_back_unless_its_command_opened_a_window(self):
        # Catches: the menu (right-click or the menu mark) leaving the app's main window over the game, or
        # handing focus away while the log-file chooser it opened is waiting; its "Close", run during the menu
        # call or only after it (Windows), leaving a timer on the destroyed window or no focus for the game.
        from types import SimpleNamespace
        for chosen, late, expected in ((None, False, ["hand back"]), (Overlay.choose_log, False, []),
                                       (Overlay.close, False, ["destroy", "hand back"]),
                                       (Overlay.close, True, ["destroy", "hand back"])):
            calls, timers = [], {}

            def after(ms, function):
                timers[f"after#{len(timers)}"] = function
                return list(timers)[-1]
            shell = SimpleNamespace(
                _menu_opens_window=False, closed=False, _menu_job=None, _message_job=None, _job=None, _picture_job=None,
                _front_job=None, focus=SimpleNamespace(hand_back=lambda: calls.append("hand back")), art=None,
                odds_worker=None, saver=None, on_close=None, auto_order=mock.Mock(), _record_games=mock.Mock(),
                prompts=FakePrompts(files=[None]),
                window=SimpleNamespace(after=after, after_cancel=timers.pop, destroy=lambda: calls.append("destroy")))
            shell._menu_closed = Overlay._menu_closed.__get__(shell)
            shell.menu = SimpleNamespace(tk_popup=lambda x, y: chosen(shell) if chosen and not late else None)
            self.assertEqual(Overlay._show_menu(shell, self.at(1, 1)), "break")
            if late:
                chosen(shell)
            if shell.closed:
                self.assertEqual(timers, {})                          # nothing left to run on the destroyed window
            for function in timers.values():                          # the timer after the menu closed
                function()
            self.assertEqual(calls, expected, (chosen, late))


class OverlayStepAsideTests(unittest.TestCase):
    """No window: the overlay gets out of the way of the app's own windows (the real Overlay methods)."""

    class Widget:
        def __init__(self, top=None, path=".!toplevel9"):
            self.top, self.path = top or self, path

        def __str__(self):
            return self.path

        def winfo_toplevel(self):
            return self.top

    class Window(Widget):
        """Answers focus_get with what `front` says; any other call is written down."""

        def __init__(self, calls):
            super().__init__(path=".!toplevel")
            self.calls, self.front = calls, None

        def focus_get(self):
            if self.front == "menu":
                raise KeyError("#menu clone")
            return self.front

        def __getattr__(self, name):
            return lambda *args, **options: self.calls.append((name,) + args)

    def overlay(self):
        from types import SimpleNamespace
        from autobattle import compat
        not_windows = mock.patch.object(compat, "IS_WIN", False)   # the real style call needs a real window
        not_windows.start()
        self.addCleanup(not_windows.stop)
        calls = []
        window = self.Window(calls)
        shell = SimpleNamespace(window=window, aside=False, _hold_until=0.0,
                                focus=SimpleNamespace(hand_back=lambda: calls.append("hand back")))
        for name in ("step_aside_check", "_app_window_in_front", "_let_go", "_drag_start", "_held"):
            setattr(shell, name, getattr(Overlay, name).__get__(shell))
        shell.window.winfo_x = shell.window.winfo_y = lambda: 0
        return shell, window, calls

    def test_the_overlay_goes_below_the_apps_own_windows_and_back_on_top_for_the_game(self):
        # Catches: 0.1.23: a click on the app brought the overlay up over it, so the window under it
        # could not be used: the overlay stayed on top of the app's own windows. And a click in the
        # "Best order" window (opened from the overlay, so it moves with it) sending both behind the game; and on
        # Windows the overlay taking the keyboard once "on top" was changed (its style not set again after it).
        from autobattle import compat
        from autobattle.gui import overlay as module
        shell, window, calls = self.overlay()
        shell.step_aside_check()                                   # the game in front: nothing changes
        main = self.Widget()
        window.front = main                                        # the app's main window was clicked
        shell.step_aside_check()
        shell.step_aside_check()                                   # applied once, not every look
        self.assertEqual(calls, [("attributes", "-topmost", False), ("lower",)])
        calls.clear()
        window.front = None                                        # the game is in front again
        shell.step_aside_check()
        self.assertEqual(calls, [("attributes", "-topmost", True)])  # on top again; nothing raised or focused
        calls.clear()
        window.front = "menu"                                      # a menu of the app is open
        shell.step_aside_check()
        window.front = self.Widget(top=window)                     # the keyboard in the overlay itself
        shell.step_aside_check()
        self.assertEqual(calls, [("attributes", "-topmost", False), ("lower",), ("attributes", "-topmost", True)])
        calls.clear()
        window.front = self.Widget(path=".!toplevel.!toplevel")    # the "Best order" window was clicked
        shell.step_aside_check()
        self.assertEqual(calls, [])
        for front, last in ((self.Widget(path="."), ("lower",)), (None, "no-activate style")):   # the main window, the game
            calls.clear()
            window.front = front
            with mock.patch.object(compat, "IS_WIN", True), \
                    mock.patch.object(module, "_no_activate_on_windows", lambda w: calls.append("no-activate style")):
                shell.step_aside_check()
            self.assertEqual((calls[0][:2], calls[1], calls[-1]), (("attributes", "-topmost"), "no-activate style", last))

    def test_a_press_on_the_overlay_never_makes_it_step_aside(self):
        # Catches: a press on the overlay (which on a Mac can make the app active for a moment before the
        # focus goes back to the game) hiding the overlay under the main window in the middle of a drag.
        from types import SimpleNamespace
        shell, window, calls = self.overlay()
        shell._drag_start(SimpleNamespace(x_root=5, y_root=5))
        window.front = self.Widget()                               # the press made the app active
        shell.step_aside_check()
        self.assertEqual(calls, [])
        shell._let_go(hand_back=True)
        shell.step_aside_check()                                   # just let go: the game is getting its focus back
        self.assertEqual(calls, ["hand back"])
        shell._hold_until = 0.0                                    # later, and the app really is in front
        shell.step_aside_check()
        self.assertEqual(calls, ["hand back", ("attributes", "-topmost", False), ("lower",)])


class OverlayBestOrderGameTests(unittest.TestCase):
    """No window: the best order is followed only for a fight of the game being played now."""

    def shell(self, games, key):
        from types import SimpleNamespace
        calls = []
        shell = SimpleNamespace(best_order_on=lambda: True, odds=SimpleNamespace(last_fight=lambda: key),
                                follower=SimpleNamespace(reader=SimpleNamespace(games=games), path="log"),
                                auto_order=SimpleNamespace(follow=lambda path, key, on, blocked=False: calls.append(key)),
                                order_shown=True, screen_height=900, cell_height=50)
        return shell, calls

    def test_the_best_order_of_an_earlier_game_is_not_followed_in_a_new_one(self):
        # Catches: the best order of the last combat carried over between games: a new game starting while
        # the older game's best order stayed on show until its own first fight.
        from autobattle.gui import overlay as module
        for games, key, followed in ((2, (1, 5, "t"), None), (2, (2, 1, "t"), (2, 1, "t")), (1, (1, 5, "t"), (1, 5, "t"))):
            shell, calls = self.shell(games, key)
            with mock.patch.object(module, "order_window_open", return_value=False):
                module.Overlay._follow_order(shell)
            self.assertEqual(calls, [followed], (games, key))


class OverlayOpeningTests(unittest.TestCase):
    """No window: the app's real way of opening the overlay, with every window part stood in."""

    def shell(self, open_overlay):
        from types import SimpleNamespace
        return SimpleNamespace(overlay=None, overlay_is_open=lambda: False, open_overlay=open_overlay, root=object(),
                               _overlay_closed=lambda: None, add_card_problems=lambda lines: None,
                               preferences=SimpleNamespace(get=lambda key: True), prompts=FakePrompts(),
                               file_menu=mock.Mock())

    def test_the_app_opens_the_real_overlay(self):
        # Catches: 0.1.12-0.1.13 never showed the overlay: the app passed best_order_on, which open_overlay
        # did not take (a TypeError at every opening; the tests' stand-in openers took it, so none failed).
        from autobattle.gui import app_shell, overlay
        made = mock.Mock(return_value="the overlay")
        with mock.patch.object(overlay.tk, "Toplevel"), mock.patch.object(overlay.app_identity, "set_icon"), \
                mock.patch.object(overlay, "float_window"), mock.patch.object(overlay, "load_cards", return_value={}), \
                mock.patch.object(overlay, "load_catalog", return_value={}), \
                mock.patch.object(overlay, "load_status", return_value={}), \
                mock.patch.object(overlay, "OddsWorker"), mock.patch.object(overlay, "OddsBoard"), \
                mock.patch.object(overlay, "ArtLoader"), mock.patch.object(overlay, "LogSaver"), \
                mock.patch.object(overlay, "Prompts"), mock.patch.object(overlay, "Overlay", made):
            shell = self.shell(overlay.open_overlay)
            app_shell.AppShell._open_overlay(shell)
        self.assertEqual(shell.prompts.errors, [])
        self.assertEqual(shell.overlay, "the overlay")
        self.assertTrue(made.call_args.kwargs["best_order_on"]())   # the setting reaches the overlay

    def test_the_mac_window_style_is_set_before_the_overlay_is_first_shown(self):
        # Catches: the "help" / "noActivates" style set after the window exists (Tk only applies it to a
        # window not yet shown), or the overlay opened without the focus keeper for its own title.
        from types import SimpleNamespace
        from autobattle import compat
        from autobattle.gui import overlay
        calls = []

        class Window:
            _w = ".overlay"

            def __init__(self, parent):
                self.tk = SimpleNamespace(call=lambda *args: calls.append(" ".join((args[1],) + args[3:])))

            def __getattr__(self, name):
                return lambda *args, **options: calls.append(name)

        made = mock.Mock(side_effect=lambda *args, **options: calls.append("contents"))
        with mock.patch.object(compat, "IS_MAC", True), mock.patch.object(compat, "IS_WIN", False), \
                mock.patch.object(overlay.tk, "Toplevel", Window), mock.patch.object(overlay, "load_cards", return_value={}), \
                mock.patch.object(overlay, "load_catalog", return_value={}), \
                mock.patch.object(overlay, "load_status", return_value={}), \
                mock.patch.object(overlay, "OddsWorker"), mock.patch.object(overlay, "OddsBoard"), \
                mock.patch.object(overlay, "ArtLoader"), mock.patch.object(overlay, "LogSaver"), \
                mock.patch.object(overlay, "Prompts"), mock.patch.object(overlay, "Overlay", made), \
                mock.patch.object(overlay.mac_focus, "for_overlay", side_effect=lambda title: calls.append(title)):
            overlay.open_overlay(object())
        style = calls.index("style help noActivates")
        shown = [i for i, name in enumerate(calls) if name in ("update", "update_idletasks", "deiconify", "winfo_id")]
        self.assertTrue(all(i > style for i in shown), calls)
        self.assertLess(style, calls.index("contents"))
        self.assertIn("Autobattler Helper — Overlay", calls)            # the focus keeper finds the window by it
        self.assertIn("title", calls[:style])

    def test_a_failure_to_open_is_said_with_its_details(self):
        # Catches: an unexpected error at opening swallowed or shown without what went wrong.
        from autobattle.gui import app_shell

        def broken(parent, **options):
            raise TypeError("made-up failure")
        shell = self.shell(broken)
        app_shell.AppShell._open_overlay(shell)
        self.assertIsNone(shell.overlay)
        self.assertEqual(len(shell.prompts.errors), 1)
        self.assertIn("couldn't be opened (TypeError: made-up failure)", shell.prompts.errors[0])
        self.assertIn("Traceback", shell.prompts.errors[0])

    def test_one_failed_look_does_not_stop_the_watch(self):
        # Catches: an error in one look ended the game watch (no overlay and no game saving until restart).
        from types import SimpleNamespace
        from autobattle.gui import app_shell
        later = []
        shell = SimpleNamespace(_job=None, looks=0, saver=None,
                                root=SimpleNamespace(after=lambda ms, f: later.append(f) or "job", after_cancel=None),
                                watcher=SimpleNamespace(check=mock.Mock(side_effect=TypeError("made up"))))
        shell.watch = lambda: None
        with self.assertRaises(TypeError):
            app_shell.AppShell.watch(shell)
        self.assertEqual((len(later), shell._job), (1, "job"))


class OverlayWindowTests(unittest.TestCase):
    """Drawn inside the shared hidden window: nothing appears on screen."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.log = self.folder / "old" / "Power.log"
        self.log.parent.mkdir()
        self.log.write_text("\n".join(recruit_log()) + "\n")
        self.logs = [self.log]
        self.prompts = FakePrompts()
        self.frame = tk.Frame(hidden_root())
        self.addCleanup(lambda: self.frame.winfo_exists() and self.frame.destroy())

    def overlay(self, **options):
        options.setdefault("detailed", True)   # most tests look at the full view
        return Overlay(self.frame, self.prompts, find=lambda: list(self.logs), start=False, **options)

    def test_shows_names_after_a_tick(self):
        # Catches: drawing before reading, or the two lists swapped.
        overlay = self.overlay()
        self.assertEqual(overlay.tick(), TICK_MS)
        self.assertEqual(overlay.shown("warband"), ["Made Up Beta", "Made Up Alpha"])
        self.assertEqual(overlay.shown("tavern"), ["Made Up Shop One", "FAKE_S2"])
        self.assertEqual(overlay.status.cget("text"), "Recruit")

    def test_odds_lines_show_newest_first_and_hide_when_empty(self):
        # Catches: odds lines missing, in the wrong order, left behind after switching logs,
        # or an odds section drawn when there is no odds board.
        board = OddsBoard({}, {}, lambda *args: None)
        stats = Stats(runs=10, wins_a=10, damage_a=30)
        overlay = self.overlay(odds=board, log_path=self.log)   # following a log resets the board, so fill it after
        board.entries = [OddsEntry(1, 1, "First", stats=stats), OddsEntry(1, 2, "Second", stats=stats)]
        overlay.tick()
        shown = overlay.shown_odds()
        self.assertEqual([line.split(":")[0] for line in shown], ["vs Second", "vs First"])
        overlay.use_log(self.log, follow_newest=False)
        overlay.render()
        self.assertEqual(overlay.shown_odds(), [])
        self.assertEqual(self.overlay().shown_odds(), [])

    def test_best_order_link_opens_one_window_for_the_last_fight(self):
        # Catches: the wrong fight or file handed over, a second search on top of the first, a click with no fight
        # that fails silently, or a link that drags the overlay instead of opening the window.
        from autobattle.gui import best_order_window
        from autobattle.gui.overlay import ALREADY_OPEN_TEXT, NO_FIGHT_TEXT, ORDER_TEXT
        self.addCleanup(best_order_window._open.clear)
        made = []

        class Opened:
            def winfo_exists(self):
                return True

            def lift(self):
                made.append("lifted")

        def beside(parent, title, make_content):
            made.append(make_content(None, None))
            return Opened()
        board = OddsBoard({}, {}, lambda *args: None)
        overlay = self.overlay(odds=board, detailed=False, log_path=self.log, beside=beside,
                               orderer=lambda window, prompts, path, key, close: (path, key))
        overlay.order_last()
        self.assertEqual((made, overlay.order_link_text()), ([], NO_FIGHT_TEXT))
        overlay._unsay()
        board.entries = [OddsEntry(1, 1, "Old"), OddsEntry(2, 5, "New", time="21:30:05.1")]
        overlay.tick()
        self.assertEqual(overlay.order_link_text(), ORDER_TEXT)
        overlay.order_last()
        self.assertEqual(made, [(self.log, (2, 5, "21:30:05.1"))])
        overlay.order_last()
        self.assertEqual(made[1:], ["lifted"])
        self.assertEqual(overlay.order_link_text(), ALREADY_OPEN_TEXT)
        for link in overlay.order_links:   # grabbing the overlay by the link drags it; only a press let go in place opens (OverlayPressTests)
            self.assertTrue(link.bind("<B1-Motion>") and link.bind("<ButtonRelease-1>"))
        overlay.toggle_details()
        self.assertTrue(overlay.order_links[1].winfo_manager())

    def test_best_order_lines_appear_only_while_the_setting_is_on(self):
        # Catches: a search for someone who didn't ask, the result drawn into a second window instead of the overlay,
        # names in the wrong order or the moved one unmarked, the room kept while off.
        from autobattle.gui import auto_order
        from autobattle.best_order import Answer, BETTER, Card

        class Auto:
            state, answer, calls = auto_order.IDLE, None, []

            def follow(self, path, key, on, blocked=False):
                self.calls.append((path, key, on))

            def stop(self):
                pass
        auto, on = Auto(), [False]
        board = OddsBoard({}, {}, lambda *args: None)
        overlay = self.overlay(odds=board, detailed=False, log_path=self.log, auto_order=auto,
                               best_order_on=lambda: on[0])
        board.entries = [OddsEntry(1, 1, "H", time="21:30:05.1")]
        overlay.tick()
        self.assertEqual((overlay.shown_order(), overlay.order_gain.winfo_manager(), auto.calls[-1][2]), (("", []), "", False))
        on[0] = True
        auto.state = auto_order.DONE
        auto.answer = Answer(BETTER, [Card("Beta", "B", 1, 1), Card("Alpha", "A", 2, 2)], (0,), "+4.00 pts win chance")
        overlay.tick()
        self.assertEqual(auto.calls[-1], (self.log, (1, 1, "21:30:05.1"), True))
        self.assertEqual(overlay.shown_order(), ("Best order: +4.00 pts win chance (simulated)", ["↔ Beta", "Alpha"]))   # no picture yet: names
        overlay.toggle_details()
        self.assertEqual(overlay.shown("order"), ["↔ Beta", "Alpha"])
        auto.answer = Answer(BETTER, [Card("Beta", "B", 1, 1), Card("Beta", "B", 4, 4)], (), "+4.00 pts win chance",
                             ("", "stronger"))
        overlay.tick()
        self.assertEqual(overlay.shown("order"), ["Beta", "Beta\n▲ stronger"])      # no stats; only where the strong one goes
        overlay.toggle_details()
        self.assertEqual(overlay.shown_order()[1], ["Beta", "Beta\n▲ stronger"])
        overlay.toggle_details()
        auto.answer = Answer(BETTER, [Card("Beta", "B", 1, 1), Card("Alpha", "A", 2, 2)], (0,), "+4.00 pts win chance")
        overlay.tick()
        self.assertEqual(overlay.headings["order"].cget("text"), "Best order: +4.00 pts win chance (simulated)")
        on[0] = False
        overlay.tick()
        self.assertEqual((overlay.shown_order(), overlay.headings["order"].winfo_manager()), (("", []), ""))

    def test_one_line_view_draws_the_best_order_as_pictures_and_names_only_while_missing(self):
        # Catches: the one-line view still writing names, a mark on the wrong copy, a name kept under a
        # picture that has arrived, pictures fetched while the setting is off.
        from autobattle.gui import auto_order
        from autobattle.best_order import Answer, BETTER, Card
        from types import SimpleNamespace
        picture = tk.PhotoImage(master=self.frame, width=4, height=6)
        have = {"B": picture}
        art = mock.Mock()
        art.image.side_effect = lambda card_id, kind, master, height=None: have.get(card_id)
        auto = SimpleNamespace(state=auto_order.DONE, follow=lambda *args, **kw: None, stop=lambda: None,
                               answer=Answer(BETTER, [Card("Beta", "B", 1, 1), Card("Beta", "B2", 4, 4)], (), "+4.00 pts win chance",
                                             ("", "stronger")))
        on = [False]
        board = OddsBoard({}, {}, lambda *args: None)
        overlay = self.overlay(odds=board, detailed=False, art=art, log_path=self.log, auto_order=auto, best_order_on=lambda: on[0])
        board.entries = [OddsEntry(1, 1, "H", time="21:30:05.1")]
        overlay.tick()
        art.image.assert_not_called()
        on[0] = True
        overlay.tick()
        self.assertEqual(overlay.shown_order()[1], ["", "Beta\n▲ stronger"])   # first copy's picture is there, the second's is not
        self.assertEqual(overlay.order_cells[0].cget("image"), str(picture))

    def test_default_view_is_one_odds_line_and_details_toggle(self):
        # Catches: anything but the odds line shown by default, pictures fetched while compact,
        # a toggle that leaves the lists empty or the menu label stale.
        board = OddsBoard({}, {}, lambda *args: None)
        art = mock.Mock()
        art.image.return_value = None   # a Mock is no picture; the window would reject it
        overlay = self.overlay(odds=board, detailed=False, art=art, log_path=self.log)   # fill the board after this
        board.entries = [OddsEntry(1, 1, "H", stats=Stats(runs=10, wins_a=6, ties=1, wins_b=3))]
        overlay.tick()
        self.assertEqual(overlay.compact_line(), "Win 60.00% · Tie 10.00% · Loss 30.00%")
        self.assertEqual(overlay.shown("warband"), [])
        art.image.assert_not_called()
        self.assertFalse(overlay.full.winfo_manager())
        overlay.toggle_details()
        self.assertTrue(overlay.full.winfo_manager())
        self.assertEqual(overlay.shown("warband"), ["Made Up Beta", "Made Up Alpha"])
        self.assertEqual(overlay.menu.entrycget(0, "label"), "Hide details")
        overlay.toggle_details()
        self.assertEqual(overlay.menu.entrycget(0, "label"), "Show details")
        self.assertEqual(self.overlay(detailed=False).compact_line(), "waiting for fight…")

    def test_saves_log_copies_at_start_on_a_new_session_and_on_close(self):
        # Catches: the overlay never saving the logs the game will delete,
        # or not saving the finished session when a new one starts.
        saves = []
        saver = LogSaver(lambda: saves.append(len(saves)), threaded=False)
        overlay = self.overlay(saver=saver)
        overlay.tick()
        self.assertEqual(len(saves), 2)  # the first tick, and taking up the newest log
        newer = self.folder / "new" / "Power.log"
        newer.parent.mkdir()
        newer.write_text("")
        self.logs = [newer, self.log]
        for _ in range(NEW_LOG_TICKS):
            overlay.tick()
        self.assertEqual(len(saves), 3)
        overlay.close()
        self.assertEqual(len(saves), 4)

    def test_no_log_says_how_to_choose_one(self):
        # Catches: a blank window with no hint when the game's log folder is missing.
        self.logs = []
        overlay = self.overlay()
        overlay.tick()
        self.assertIn("Choose log file", overlay.status.cget("text"))
        self.assertEqual(overlay.shown("warband"), [])

    def test_switches_to_a_newer_log_only_when_following_the_newest(self):
        # Catches: staying on last session's log after the game starts a new
        # one, and dropping a log the user chose by hand.
        overlay = self.overlay()
        overlay.tick()
        newer = self.folder / "new" / "Power.log"
        newer.parent.mkdir()
        newer.write_text("")
        self.logs = [newer, self.log]
        for _ in range(NEW_LOG_TICKS):
            overlay.tick()
        self.assertEqual(overlay.follower.path, newer)
        self.assertEqual(overlay.shown("warband"), [])

        self.prompts.files.append(str(self.log))
        overlay.choose_log()
        for _ in range(NEW_LOG_TICKS + 1):
            overlay.tick()
        self.assertEqual(overlay.follower.path, self.log)
        self.assertEqual(overlay.shown("tavern"), ["Made Up Shop One", "FAKE_S2"])

    def test_close_removes_the_overlay(self):
        # Catches: a close button that leaves the window (or its timer) behind.
        overlay = self.overlay()
        overlay.close()
        self.assertFalse(self.frame.winfo_exists())



# ---- card pictures and text -------------------------------------------------
def card_png():
    """A made-up whole-card picture, the size of the real ones (256 x 388)."""
    return png(256, 388)


class FakeFetch:
    """Stands in for the network: records each URL and thread; answers with a
    picture, or fails like an offline computer."""

    def __init__(self, offline=False, data=None):
        self.offline = offline
        self.data = data if data is not None else png(4, 44)
        self.card = card_png()  # whole-card pictures: the size portraits are cut from
        self.urls = []
        self.threads = []

    def __call__(self, url):
        self.urls.append(url)
        self.threads.append(threading.current_thread())
        if self.offline:
            raise urllib.error.URLError("no network")
        return self.card if "/bgs/" in url and self.data.startswith(b"\x89PNG") else self.data


def fake_cards():
    return {"FAKE_A": CardInfo("FAKE_A", "Made Up Alpha", "MINION", 1, 1, 1, [], [],
                               "<b>Made-up:</b> does\na thing.[x]", False)}


class FolderCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)


class CardArtTests(FolderCase):
    def test_fetches_once_then_uses_the_saved_picture(self):
        # Catches: downloading the same picture every time it is shown, or
        # asking the wrong address for a kind.
        fetch = FakeFetch()
        path = fetch_art("FAKE_A", CARD, self.folder, fetch)
        self.assertEqual(path.read_bytes(), fetch.card)
        self.assertEqual(fetch_art("FAKE_A", CARD, self.folder, fetch), path)
        self.assertEqual(fetch.urls, [SOURCES[CARD].format(card="FAKE_A")])

    def test_offline_or_not_a_png_leaves_nothing_behind(self):
        # Catches: saving an error page as a picture, or crashing when offline.
        for fetch in (FakeFetch(offline=True), FakeFetch(data=b"<html>404</html>")):
            with self.assertRaises(DataError):
                fetch_art("FAKE_A", CARD, self.folder, fetch)
        self.assertEqual(list(self.folder.rglob("*")), [])

    def test_a_damaged_saved_picture_is_fetched_again_and_a_cut_short_one_is_refused(self):
        # Catches: saved pictures that were cut
        # short; the lookup took any file as found, so no window could draw them and none was fetched again.
        path = art_path("FAKE_A", CARD, self.folder)
        path.parent.mkdir(parents=True)
        path.write_bytes(card_png()[:400])
        self.assertIsNone(cached("FAKE_A", CARD, self.folder))
        with self.assertRaises(DataError):
            fetch_art("FAKE_A", CARD, self.folder, lambda url: card_png()[:-12])
        self.assertEqual(path.read_bytes(), card_png()[:400])        # a cut download never replaces it
        self.assertEqual(fetch_art("FAKE_A", CARD, self.folder, FakeFetch()).read_bytes(), card_png())
        self.assertEqual(cached("FAKE_A", CARD, self.folder), path)

    def test_a_download_that_stops_early_raises(self):
        # Catches: the cause of the damaged pictures: reading a fixed amount hands back whatever part
        # arrived when the connection closes early, with no error.
        class Response(io.BytesIO):
            headers = {"Content-Length": "5000"}
        with mock.patch("urllib.request.urlopen", lambda *a, **k: Response(card_png()[:100])):
            with self.assertRaises(OSError):
                card_art._fetch("https://example.invalid/a.png")
        whole = card_png()

        class Whole(io.BytesIO):
            headers = {"Content-Length": str(len(whole))}
        with mock.patch("urllib.request.urlopen", lambda *a, **k: Whole(whole)):
            self.assertEqual(card_art._fetch("https://example.invalid/a.png"), whole)

    def test_golden_card_uses_its_normal_cards_file(self):
        # Catches: missing pictures — the art site has none for golden
        # ids ("_G": 404). A golden id must use the normal file: no download
        # of "_G", no second copy.
        png = card_png()
        asked = []

        def fetch(url):
            asked.append(url)
            return png
        self.assertIsNone(cached("FAKE_A_G", CARD, self.folder))
        path = fetch_art("FAKE_A_G", CARD, self.folder, fetch)
        self.assertEqual(path, art_path("FAKE_A", CARD, self.folder))
        self.assertEqual(asked, [SOURCES[CARD].format(card="FAKE_A")])
        self.assertEqual(cached("FAKE_A_G", CARD, self.folder), path)
        self.assertEqual(fetch_art("FAKE_A_G", CARD, self.folder, fetch), path)
        self.assertEqual(len(asked), 1)
        self.assertEqual([p.name for p in path.parent.iterdir()], ["FAKE_A.png"])

    def test_fetch_all_skips_saved_and_reports_missing(self):
        # Catches: the bulk tool re-downloading saved pictures, or dying on a
        # picture the site lacks.
        from tools.fetch_all_art import fetch_all
        asked = []

        def fetch(url):
            asked.append(url)
            if "GONE" in url:
                raise OSError("HTTP Error 404: Not Found")
            return card_png()
        fetch_art("HAVE", CARD, self.folder, fetch)
        asked.clear()
        saved, there, missing = fetch_all(["HAVE", "NEW", "GONE"], 2, 0, self.folder, fetch)
        self.assertEqual((saved, there, sorted(missing)), (1, 1, ["GONE"]))
        self.assertEqual(len(asked), 2)

    def test_older_golden_ids_use_the_normal_picture(self):
        # Catches: missing overlay pictures — golden ids without "_G"
        # (e.g. TB_BaconUps_093) have no picture on the site, nor a mapping.
        def card(cid, name, golden):
            return CardInfo(cid, name, "MINION", 1, 1, 1, [], [], "", golden, battlegrounds=True)
        cards = {"FAKE_N": card("FAKE_N", "Made Up Cat", False),
                 "OLD_UPS_1": card("OLD_UPS_1", "Made Up Cat", True),
                 "FAKE_Nt": card("FAKE_Nt", "Made Up Kitten", False),
                 "FAKE_N_Gt": card("FAKE_N_Gt", "Made Up Kitten", True)}
        found = card_art.build_golden_map(cards)
        self.assertEqual(found, {"OLD_UPS_1": "FAKE_N", "FAKE_N_Gt": "FAKE_Nt"})
        (self.folder / card_art.GOLDEN_MAP).write_text(json.dumps(found))
        self.assertEqual(art_path("OLD_UPS_1", CARD, self.folder), art_path("FAKE_N", CARD, self.folder))

    def test_golden_list_made_after_the_first_lookup_is_still_found(self):
        # Catches: the empty golden list being remembered while card data was not imported yet,
        # so older golden ids stayed pictureless until the app restarted.
        folder = self.folder / "later"
        self.assertEqual(art_path("OLD_UPS_1", CARD, folder).name, "OLD_UPS_1.png")
        folder.mkdir()
        (folder / card_art.GOLDEN_MAP).write_text(json.dumps({"OLD_UPS_1": "FAKE_N"}))
        self.assertEqual(art_path("OLD_UPS_1", CARD, folder).name, "FAKE_N.png")

    def test_check_counts_what_the_app_finds_and_import_keeps_it_findable(self):
        # Catches: pictures the app cannot find (wrong id form, golden, not copied by the card-data
        # import into the app's own folder), and the app looking outside its card-data folder.
        from autobattle import card_data_import, paths
        from tools.fetch_all_art import coverage

        def card(cid, golden=False, bg=True, kind="MINION"):
            return CardInfo(cid, cid, kind, 1, 1, 1, [], [], "", golden, battlegrounds=bg)
        cards = {"FAKE_N": card("FAKE_N"), "FAKE_N_G": card("FAKE_N_G", True), "FAKE_GONE": card("FAKE_GONE"),
                 "FAKE_SPELL": card("FAKE_SPELL", kind="SPELL"), "FAKE_OTHER": card("FAKE_OTHER", bg=False)}
        cards["FAKE_CUT"] = card("FAKE_CUT")
        source, target = self.folder / "src", self.folder / "app"
        (source / "card_art" / "card").mkdir(parents=True)
        (source / "card_art" / "card" / "FAKE_N.png").write_bytes(card_png())
        (source / "card_art" / "card" / "FAKE_CUT.png").write_bytes(card_png()[:300])   # cut short
        (source / "tavern_rules.json").write_text("{}")
        self.assertEqual(coverage(cards, source / "card_art"), (2, ["FAKE_CUT", "FAKE_GONE"]))
        card_data_import.import_card_data(source, dest=target)
        self.assertEqual(coverage(cards, target / "card_art"), (2, ["FAKE_CUT", "FAKE_GONE"]))
        # the Minions card view's own lookup: catalog names -> card ids -> the saved picture
        from autobattle.catalog_minions import add_catalog_minions
        from autobattle.library import Library
        from autobattle.replay_fight import card_ids_by_name
        library = Library(self.folder / "library.json")
        add_catalog_minions(library, cards, {})
        ids = card_ids_by_name(library, cards)
        drawn = sorted(ids[n] for n in library.catalog if cached(ids[n], CARD, target / "card_art"))
        self.assertEqual(drawn, ["FAKE_N", "FAKE_N_G"])
        self.assertEqual(card_art.ART_DIR, paths.CARD_DATA_DIR / "card_art")
        self.assertEqual(ArtLoader().folder, card_art.ART_DIR)   # every window's pictures come from there

    def test_ids_from_the_log_cannot_leave_the_folder(self):
        # Catches: a card id like "../x" writing outside data/card_art.
        with self.assertRaises(DataError):
            art_path("../x", CARD, self.folder)


class ArtLoaderTests(FolderCase):
    def test_picture_is_shrunk_to_fit(self):
        # Catches: a picture drawn past its largest size, making each row huge.
        loader = ArtLoader(self.folder, FakeFetch(), threaded=False)
        image = loader.image("FAKE_A", CARD, hidden_root())
        self.assertLessEqual(image.height(), MAX_HEIGHT[CARD])

    def test_failed_picture_is_said_and_asked_for_again_later(self):
        # Catches: hitting the network every second for a picture that does not exist; and a failure that is silent and never retried until
        # the app restarts. No window: a failed picture never reaches Tk.
        fetch, now, said = FakeFetch(offline=True), [100.0], []
        loader = ArtLoader(self.folder, fetch, threaded=False, clock=lambda: now[0],
                           say=lambda key, reason, detail: said.append((key, reason)))
        for _ in range(3):
            self.assertIsNone(loader.image("FAKE_A", CARD, None))
        self.assertEqual(len(fetch.urls), 1)
        self.assertEqual(said, [(("FAKE_A", CARD), art_loader.OFFLINE)])
        self.assertEqual(art_loader.unavailable_note(loader.failed),
                         "1 minion has no picture (couldn't reach the picture site). Trying again every minute.")
        now[0] += art_loader.RETRY_S
        self.assertTrue(loader.collect(None))   # due again: the window redraws, which asks for it
        loader.image("FAKE_A", CARD, None)
        self.assertEqual(len(fetch.urls), 2)
        self.assertEqual(loader.retry_now(), 1)
        loader.image("FAKE_A", CARD, None)
        self.assertEqual(len(fetch.urls), 3)
        self.assertIsNone(loader.image("?", CARD, None))   # no card id: nothing to fetch, not counted
        self.assertEqual(len(loader.failed), 1)

    def test_missing_pictures_note(self):
        # Catches: a note when nothing is missing, a wrong count, or blaming the network for a picture the site lacks.
        note = art_loader.unavailable_note
        self.assertEqual(note({}), "")
        failed = {("A", CARD): (0, art_loader.OFFLINE), ("B", CARD): (0, art_loader.NOT_THERE)}
        self.assertEqual(note(failed), "2 minions have no picture (couldn't load them). Trying again every minute.")
        http = DataError("x")
        http.__cause__ = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        self.addCleanup(http.__cause__.close)
        self.assertEqual(art_loader.failure_reason(http), art_loader.NOT_THERE)

    def test_download_runs_off_the_window_thread(self):
        # Catches: fetching on the window's thread, which freezes it while it waits.
        fetch = FakeFetch()
        loader = ArtLoader(self.folder, fetch)
        self.addCleanup(loader.stop)
        self.assertIsNone(loader.image("FAKE_A", CARD, hidden_root()))
        deadline = time.monotonic() + 5
        while not loader.collect(hidden_root()) and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNotNone(loader.image("FAKE_A", CARD, hidden_root()))
        self.assertNotEqual(fetch.threads, [threading.main_thread()])
        self.assertEqual(len(fetch.threads), 1)

    def test_pictures_are_freed_on_the_window_thread(self):
        # Catches: the download thread holding the loader, so the loader and its pictures are
        # freed on that thread when it stops ("main thread is not in main loop" in Tk). No window.
        freed = []
        loader = ArtLoader(self.folder, FakeFetch(offline=True))
        loader.image("FAKE_A", CARD, None)       # starts the download thread
        worker = loader._threads[0]
        loader.images["stand-in"] = FreedOn(freed)
        loader.stop()
        del loader
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(freed, [threading.main_thread()])

    def test_several_downloads_at_once_and_a_picture_asked_again_goes_first(self):
        # Catches: the best order's pictures coming late: a whole warband's pictures fetched one
        # after another, and the order's pictures waiting behind ones asked for earlier. No window.
        started, release = [], threading.Event()

        def slow(url):
            started.append(url)
            release.wait(5)
            return card_png()
        loader = ArtLoader(self.folder, slow, workers=3)
        self.addCleanup(loader.stop)
        self.addCleanup(release.set)
        for card_id in ("FAKE_A", "FAKE_B", "FAKE_C"):
            self.assertFalse(loader.want(card_id, CARD))
        deadline = time.monotonic() + 5
        while len(started) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(started), 3)   # all three at once, none waiting for another to finish
        for card_id in ("FAKE_D", "FAKE_E"):
            loader.want(card_id, CARD)
        loader.want("FAKE_D", CARD)          # asked again (the order now shows it): it goes first
        self.assertEqual(loader._asks.take(), ("FAKE_D", CARD))
        release.set()
        deadline = time.monotonic() + 5
        while len(loader.pending) > 1 and time.monotonic() < deadline:   # FAKE_D was taken out above: stays pending
            loader.collect(None)
            time.sleep(0.01)
        self.assertTrue(loader.want("FAKE_A", CARD))   # arrived: saved, no window needed to know it

    def test_order_picture_timing_line(self):
        # Catches: no way to see how late the best order's pictures come.
        from autobattle.page_timing import GIVE_UP_S, OrderPictureTimer
        lines, now = [], [0.0]
        timer = OrderPictureTimer(write=lines.append, clock=lambda: now[0], now=lambda: datetime(2001, 1, 1, 12, 0))
        timer.shown("a", 5, 5)
        timer.shown("a", 5, 5)
        timer.shown("b", 5, 2)
        now[0] += 2.5
        timer.shown("b", 5, 5)
        timer.shown("c", 4, 1)
        now[0] += GIVE_UP_S
        timer.shown("c", 4, 3)
        timer.shown("c", 4, 4)
        self.assertEqual(lines, ["2001-01-01 12:00:00 overlay: best order: 5 pictures, 5 ready when it showed",
                                 "2001-01-01 12:00:00 overlay: best order: 5 pictures, 2 ready when it showed, "
                                 "the last arrived after 2500 ms",
                                 "2001-01-01 12:00:00 overlay: best order: 4 pictures, 1 ready when it showed, "
                                 "1 still missing after 30 s"])


class OverlayCardTests(FolderCase):
    def setUp(self):
        super().setUp()
        self.log = self.folder / "Power.log"
        self.log.write_text("\n".join(recruit_log()) + "\n")
        self.frame = tk.Frame(hidden_root())
        self.addCleanup(lambda: self.frame.winfo_exists() and self.frame.destroy())

    def overlay(self, fetch, cards):
        art = ArtLoader(self.folder / "art", fetch, threaded=False)
        overlay = Overlay(self.frame, FakePrompts(), find=lambda: [self.log], start=False, cards=cards, art=art, detailed=True)
        overlay.tick()
        return overlay

    def row(self, overlay, which, index):
        return overlay._rows[which][index]

    def test_cells_get_the_card_picture_and_hover_shows_it_bigger(self):
        # Catches: no picture in the cells, a cut or stretched picture, or a
        # second download of the card for the hover.
        fetch = FakeFetch()
        with mock.patch.object(window_fit, "FORCED_SCREEN", (1920, 1080)):   # a screen tall enough: no shrinking
            overlay = self.overlay(fetch, fake_cards())
        image = self.row(overlay, "warband", 0).cget("image")
        self.assertTrue(str(image))
        # The whole card, shrunk evenly: 256 x 388 at a quarter.
        size = [int(self.frame.tk.call("image", d, image)) for d in ("width", "height")]
        self.assertEqual(size, [64, CELL_HEIGHT])
        self.assertTrue(all("/bgs/" in url for url in fetch.urls))
        fetched = len(fetch.urls)
        overlay.show_details(self.row(overlay, "warband", 1).seen)  # Alpha
        self.assertTrue(str(overlay.details_image.cget("image")))
        self.assertEqual(overlay.details_text.cget("text"), "Made-up: does a thing.")
        self.assertEqual(len(fetch.urls), fetched)
        overlay.hide_details()
        self.assertFalse(overlay.details.winfo_manager())

    def test_spell_named_from_card_file_and_opponent_heading(self):
        # Catches: a tavern spell shown by its card id when the log gave no
        # name, or the opponent's list or hero not drawn.
        cards = {**fake_cards(), "FAKE_SP": CardInfo("FAKE_SP", "Made Up Spell", "BATTLEGROUND_SPELL",
                                                     1, 0, 0, [], [], "Does magic.", False)}
        overlay = self.overlay(FakeFetch(offline=True), cards)
        self.assertEqual(overlay.shown("spells"), ["Made Up Spell"])
        self.log.write_text("\n".join(recruit_log() + combat_lines()) + "\n")
        overlay.use_log(self.log, follow_newest=False)
        overlay.tick()
        self.assertEqual(overlay.shown("opponent"), ["FAKE_O"])
        self.assertEqual(overlay.headings["opponent"].cget("text"), "Opponent: Made Up Foe")

    def test_offline_shows_names_and_text(self):
        # Catches: an empty or broken overlay when pictures can't be had.
        overlay = self.overlay(FakeFetch(offline=True), fake_cards())
        self.assertEqual(overlay.shown("warband"), ["Made Up Beta", "Made Up Alpha"])
        self.assertFalse(str(self.row(overlay, "warband", 0).cget("image")))
        overlay.show_details(self.row(overlay, "warband", 1).seen)
        self.assertEqual(overlay.details_text.cget("text"), "Made Up Alpha\nMade-up: does a thing.")

    def test_without_card_file_says_where_text_comes_from(self):
        # Catches: a silent blank hover when data/cards/cards.json is missing.
        overlay = self.overlay(FakeFetch(offline=True), {})
        overlay.show_details(self.row(overlay, "tavern", 0).seen)
        self.assertIn(NO_CARD_FILE, overlay.details_text.cget("text"))


if __name__ == "__main__":
    unittest.main()

