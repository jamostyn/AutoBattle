"""mac_focus: keeping the game in front when the overlay is pressed. The logic with a stand-in for the
system (no window); one check of the real Objective-C calls, which runs only on a Mac with a window
(such as GitHub's Mac runner), never in a sandbox."""

import inspect
import sys
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from autobattle.gui import mac_focus
from autobattle.gui.overlay import Overlay
from tests.helpers import hidden_root

GAME, OWN = 4242, 100


class Apps:
    """Stands in for mac_focus.CocoaApps (same questions, checked against its real signatures)."""

    def __init__(self, active=False, front=GAME, prevents=False):
        self.active, self.front, self.prevents = active, front, prevents
        self.activated, self.asked = [], []

    def app_active(self):
        return self.active

    def front_pid(self):
        return self.front

    def activate(self, pid):
        self.activated.append(pid)
        self.active = False
        return True

    def prevent_activation(self, title):
        self.asked.append(title)
        return self.prevents


def keeper(apps):
    said = []
    return mac_focus.MacFocus(apps, "Overlay", own_pid=OWN, say=said.append), said


class HandBack(unittest.TestCase):
    def test_the_stand_in_asks_what_the_real_one_answers(self):
        # Catches: the stand-in drifting from the real class, so these tests pass while the real one breaks.
        for name in ("app_active", "front_pid", "activate", "prevent_activation"):
            self.assertEqual(inspect.signature(getattr(Apps, name)), inspect.signature(getattr(mac_focus.CocoaApps, name)))

    def test_a_press_that_made_the_app_active_gives_the_game_its_focus_back(self):
        # Catches: a press on the overlay left the app's main window over the game; so did a
        # drag longer than the overlay's once-a-second look, which found the app active and forgot the game.
        apps = Apps()
        focus, said = keeper(apps)
        focus.look()                     # the game in front
        apps.active = True               # the press made the app active
        focus.hand_back()
        self.assertEqual(apps.activated, [GAME])
        self.assertEqual(said, ["Overlay (Mac): clicks on it make the app active; focus is handed back to the game."])
        shell = SimpleNamespace(focus=focus, _hold_until=0.0, tick=lambda: 1000, window=mock.Mock())
        shell.window.winfo_x.return_value = shell.window.winfo_y.return_value = 0
        for name in ("_loop", "_held", "_note_front", "_drag_start", "_let_go"):
            setattr(shell, name, getattr(Overlay, name).__get__(shell))
        shell._loop()                    # the game in front
        shell._drag_start(SimpleNamespace(x_root=5, y_root=5))
        apps.active = True               # the press made the app active
        shell._loop()                    # a second later, still dragging
        shell._let_go(hand_back=True)
        self.assertEqual(apps.activated, [GAME, GAME])

    def test_nothing_is_handed_back_when_the_app_was_in_front_or_stayed_inactive(self):
        # Catches: focus taken from the app while the person was using it, or given away for no press.
        apps = Apps()
        focus, _ = keeper(apps)
        focus.look()                     # the game in front
        apps.active = True
        focus.look()                     # then the helper itself (the person switched to it)
        focus.hand_back()
        apps2 = Apps(front=OWN)
        focus2, _ = keeper(apps2)
        focus2.look()
        apps2.active = True
        focus2.hand_back()
        apps3 = Apps(prevents=True)
        focus3, said = keeper(apps3)
        focus3.look()
        focus3.hand_back()               # the system kept the app inactive: nothing to do
        self.assertEqual(apps.activated + apps2.activated + apps3.activated, [])
        self.assertEqual(said, ["Overlay (Mac): clicks on it no longer make the app active."])

    def test_the_window_is_looked_for_until_it_exists_and_said_once(self):
        # Catches: the window asked for only once, before Tk made it (the overlay's first look comes before it is shown).
        apps = Apps(prevents=None)
        focus, said = keeper(apps)
        focus.look()
        apps.prevents = True
        focus.look()
        focus.look()
        self.assertEqual((apps.asked, focus.way, len(said)), (["Overlay", "Overlay"], "prevented", 1))

    def test_a_failing_system_call_turns_it_off_and_never_stops_the_overlay(self):
        # Catches: an error from the system escaping into the overlay's once-a-second loop or a press.
        apps = Apps()
        apps.front_pid = mock.Mock(side_effect=OSError("made up"))
        focus, said = keeper(apps)
        focus.look()
        focus.look()
        focus.hand_back()
        self.assertEqual(apps.front_pid.call_count, 1)
        self.assertEqual(len(said), 2)
        self.assertIn("OSError: made up", said[1])

    def test_nothing_runs_off_a_mac_or_in_the_sandbox(self):
        with mock.patch.object(mac_focus.objc, "enabled", return_value=False):
            self.assertIsInstance(mac_focus.for_overlay("Overlay"), mac_focus.NoFocus)


@unittest.skipUnless(sys.platform == "darwin", "Mac only")
class RealCalls(unittest.TestCase):
    """The real Objective-C calls, with Tk's own application object (made by the hidden window first: an
    application object made before Tk's would break Tk). Shows nothing on screen."""

    def test_each_call_answers_without_crashing(self):
        # Catches: a wrong argument or answer type in a call (on a Mac that can crash Python, not just fail).
        root = hidden_root()
        from autobattle.gui import objc
        if not objc.enabled():
            self.skipTest("no Objective-C here")
        window = tk.Toplevel(root)
        window.withdraw()
        window.title("mac_focus probe")
        window.winfo_id()                # Tk makes the system window now, still hidden
        try:
            apps = mac_focus.CocoaApps(objc.Runtime())
            self.assertIsInstance(apps.app_active(), bool)
            front = apps.front_pid()
            self.assertTrue(front is None or isinstance(front, int))
            self.assertIs(apps.activate(2 ** 30), False)               # no such app
            self.assertIn(apps.prevent_activation("mac_focus probe"), (True, False, None))
            print(f"mac_focus probe: prevents activation = {apps.prevent_activation('mac_focus probe')}", file=sys.stderr)
        finally:
            window.destroy()


if __name__ == "__main__":
    unittest.main()
