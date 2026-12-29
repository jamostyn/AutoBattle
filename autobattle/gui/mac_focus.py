"""Keep the game in front while the overlay is pressed, dragged or clicked (macOS).

Why: Tk's "help" + "noActivates" window style only stops the overlay taking the keyboard; it is still an
ordinary Mac window, so a mouse press on it makes the whole app active, and the app's main window comes
forward just behind the overlay (also while it is dragged). Two ways, the first that works:
1. Ask the system not to activate the app for clicks on the overlay's window (`_setPreventsActivation:`,
   an undocumented Cocoa call, used only if the window answers to it).
2. Otherwise hand the focus back: the overlay calls `look()` every second and when the pointer enters it,
   but never during a press (the app is active then because of the press, and the game would be forgotten);
   while the app is not the active one, the app in front (the game) is remembered. After a press that
   made the app active, `hand_back()` makes that app active again, so the main window goes behind the game.
`NoFocus` (every other system, and tests) does nothing. All calls go through `objc.Runtime`; tests pass a
stand-in with the same four questions (`CocoaApps`)."""

import ctypes
import os
import sys

from . import objc

ACTIVATE_IGNORING_OTHER_APPS = 1 << 1   # NSApplicationActivateIgnoringOtherApps


class NoFocus:
    """Nothing to do (not a Mac, in a sandbox, or a test)."""
    way = "none"

    def look(self):
        pass

    def hand_back(self):
        pass


class CocoaApps:
    """The four questions mac_focus asks the system, through the Objective-C runtime."""

    def __init__(self, runtime):
        self.rt = runtime

    def _app(self):
        return self.rt.send(self.rt.cls("NSApplication"), "sharedApplication")

    def app_active(self):
        return bool(self.rt.send(self._app(), "isActive", result=ctypes.c_bool))

    def front_pid(self):
        """The process id of the app in front, or None."""
        front = self.rt.send(self.rt.send(self.rt.cls("NSWorkspace"), "sharedWorkspace"), "frontmostApplication")
        return self.rt.send(front, "processIdentifier", result=ctypes.c_int) if front else None

    def activate(self, pid):
        """Make the app with this process id the active one (this app yields to it first where the system asks
        for that, macOS 14 and later). False when it is gone."""
        other = self.rt.send(self.rt.cls("NSRunningApplication"), "runningApplicationWithProcessIdentifier:", pid,
                             kinds=[ctypes.c_int])
        if not other:
            return False
        if self.rt.responds(self._app(), "yieldActivationToApplication:"):
            self.rt.send(self._app(), "yieldActivationToApplication:", other)
        return bool(self.rt.send(other, "activateWithOptions:", ACTIVATE_IGNORING_OTHER_APPS,
                                 result=ctypes.c_bool, kinds=[ctypes.c_ulong]))

    def prevent_activation(self, title):
        """For the window titled `title`: None while it does not exist yet, True when clicks on it no longer
        activate the app, False when the system has no such call."""
        windows = self.rt.send(self._app(), "windows")
        for index in range(self.rt.send(windows, "count", result=ctypes.c_ulong)):
            window = self.rt.send(windows, "objectAtIndex:", index, kinds=[ctypes.c_ulong])
            if self.rt.text(self.rt.send(window, "title")) != title:
                continue
            if not self.rt.responds(window, "_setPreventsActivation:"):
                return False
            self.rt.send(window, "_setPreventsActivation:", True, result=None, kinds=[ctypes.c_bool])
            return True
        return None


class MacFocus:
    """See the module text. apps: a CocoaApps (tests: a stand-in). say: where the one line saying which way
    is used goes (stderr: the terminal when run from source)."""

    def __init__(self, apps, title, own_pid=None, say=None):
        self.apps, self.title = apps, title
        self.own_pid = os.getpid() if own_pid is None else own_pid
        self.say = say or (lambda line: print(line, file=sys.stderr))
        self.way = "waiting"      # "waiting" (window not made yet), "prevented", "hand back"
        self.other_pid = None     # the app in front at the last look while this one was not active

    def look(self):
        try:
            if self.way == "waiting":
                done = self.apps.prevent_activation(self.title)
                if done is not None:
                    self.way = "prevented" if done else "hand back"
                    self.say("Overlay (Mac): " + ("clicks on it no longer make the app active." if done else
                                                 "clicks on it make the app active; focus is handed back to the game."))
            if self.apps.app_active():
                self.other_pid = None   # the helper itself is in front: nothing to hand back to
            else:
                pid = self.apps.front_pid()
                self.other_pid = pid if pid and pid != self.own_pid else None
        except Exception as err:  # noqa: BLE001 - never stop the overlay over focus
            self._give_up(err)

    def hand_back(self):
        """After a press on the overlay: if it made this app active, give the game its focus back."""
        try:
            if self.other_pid is not None and self.apps.app_active():
                self.apps.activate(self.other_pid)
        except Exception as err:  # noqa: BLE001
            self._give_up(err)

    def _give_up(self, err):
        self.say(f"Overlay (Mac): keeping the game in front failed ({type(err).__name__}: {err}); turned off.")
        self.look = self.hand_back = lambda: None


def for_overlay(title):
    """The focus keeper for the overlay window titled `title`: MacFocus on a Mac, else NoFocus."""
    if not objc.enabled():
        return NoFocus()
    try:
        return MacFocus(CocoaApps(objc.Runtime()), title)
    except OSError:
        return NoFocus()
