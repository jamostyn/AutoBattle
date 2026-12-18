"""The Check for updates button, the way a person uses it: check, say Yes, the update runs in the background,
then the app restarts. Real Tk (window tests; they skip where no window can start), a made-up backend.

Catches: "Updating..." waiting forever because a grab was left on a window nobody can see, so the
restart never came; and the guard that must stay: a form the person can see still holds the restart back."""

import tkinter as tk
import unittest
from unittest import mock

from autobattle.gui import update_button
from autobattle.gui.update_button import UpdateButton

from .helpers import hidden_root, wait_until


class MadeUpBackend:
    AUTOMATIC = False

    def check(self):
        return ["Version 9.9.9", "Something new"]

    def apply(self):
        return None


class UpdateRestarts(unittest.TestCase):
    def setUp(self):
        self.root = hidden_root()
        self.top = tk.Toplevel(self.root)
        self.top.attributes("-alpha", 0.0)   # shown (so a grab is real) but never visible
        self.addCleanup(self.top.destroy)
        self.restarts = []
        self.button = UpdateButton(self.top, lambda: self.restarts.append(1), MadeUpBackend())
        self.button.pack()
        patch = mock.patch.object(update_button, "show_message", return_value="Yes")
        patch.start()
        self.addCleanup(patch.stop)

    def form(self, then_hide):
        """A window holding the grab, as a form does; then_hide: it is hidden but keeps the grab."""
        window = tk.Toplevel(self.top)
        window.attributes("-alpha", 0.0)
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())
        window.update()
        window.grab_set()
        if then_hide:
            window.withdraw()
            self.root.update()
            if not self.root.tk.call("grab", "current"):
                self.skipTest("this Tk lets go of a hidden window's grab by itself")
        return window

    def test_yes_restarts_even_with_a_grab_left_on_a_hidden_window(self):
        self.form(then_hide=True)
        self.button.clicked()
        self.assertTrue(wait_until(self.top, lambda: self.restarts, seconds=10),
                        f"still showing {self.button.cget('text')!r}: the restart never came")

    def test_a_form_the_person_can_see_holds_the_restart_until_it_closes(self):
        form = self.form(then_hide=False)
        self.button.clicked()
        wait_until(self.top, lambda: self.restarts, seconds=1)
        self.assertEqual(self.restarts, [], "restarted while a visible form was open")
        form.destroy()
        self.assertTrue(wait_until(self.top, lambda: self.restarts, seconds=10))


if __name__ == "__main__":
    unittest.main()
