"""Every scroll area takes the mouse wheel and the Mac trackpad's two-finger gestures (Tk 9 sends those
only as <TouchpadScroll>): pixel canvases through FingerScroll, everything else through the workspace's
shared scroll part (gui/finger_scroll.scroll_area)."""

import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from autobattle import scroll_offset as so
from tests.helpers import hidden_root

GUI = Path(__file__).resolve().parent.parent / "autobattle" / "gui"
SCROLLING = r"(?:tk\.Canvas|tk\.Text|tk\.Listbox|ttk\.Treeview)"
# What gives a widget wheel and trackpad scrolling: the pixel scroller, the shared part, or a helper that calls it.
HANDLED = ("FingerScroll", "scroll_area", "copyable_table", "copyable_list", "make_read_only")


class EveryAreaTests(unittest.TestCase):
    def test_every_widget_with_a_scroll_bar_scrolls_with_the_wheel_and_trackpad(self):
        """Catches: a new table, list, text box or canvas with a scroll bar that a trackpad gesture can't
        move on a Mac with Tk 9 (no wheel or gesture binding, owner: "gesture scrolling in every app")."""
        missing = []
        for path in sorted(GUI.rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            built = dict(re.findall(r"(self\.\w+|\b\w+)\s*=\s*(" + SCROLLING + r")\(", source))
            for name in set(re.findall(r"(self\.\w+|\b\w+)\.configure\([^)]*yscrollcommand", source)):
                if name not in built:
                    continue   # made by a helper (read_only_text, make_table, ...) that already handles it
                handled = "|".join(HANDLED)
                if not re.search(r"(?:" + handled + r")\(\s*" + re.escape(name) + r"\b", source):
                    missing.append(f"{path.name}: {name}")
        self.assertEqual(missing, [])
        import inspect
        from autobattle.gui import copyable   # tkinter is importable everywhere; no window is made
        for helper in (copyable.copyable_table, copyable.copyable_list, copyable.make_read_only):
            self.assertIn("scroll_area(", inspect.getsource(helper), helper.__name__)

    def test_trackpad_amounts_are_read_as_the_shared_part_reads_them(self):
        """Catches: the pixel canvases and the other areas reading Tk 9's packed trackpad amount
        differently (one would scroll the wrong way or jump)."""
        from autobattle.gui import finger_scroll   # tkinter is importable everywhere; no window is made
        for dy in (-300, -7, -1, 0, 1, 7, 300):
            for dx in (-5, 0, 5):
                delta = ((dx & 0xFFFF) << 16) | (dy & 0xFFFF)
                self.assertEqual(so.touchpad_pixels(delta), -finger_scroll.shared_scroll.touchpad_dy(delta))
                self.assertEqual(so.touchpad_pixels(delta), -dy)


class ScrollAreaWindowTests(unittest.TestCase):
    def test_wheel_and_trackpad_inside_a_scroll_area_move_it_but_not_over_a_table_in_it(self):
        """Catches: the effect form, Tavern odds page and Replay table room not moving with the wheel or a
        two-finger gesture over their content, or moving together with a table inside them (both scroll)."""
        import tkinter as tk
        from tkinter import ttk
        from autobattle.gui import finger_scroll
        from autobattle.gui.copyable import copyable_table
        from autobattle.gui.window_fit import ScrollArea

        root = hidden_root()
        top = tk.Toplevel(root)
        try:
            area = ScrollArea(top, max_height=100)
            area.pack()
            labels = [ttk.Label(area.body, text=f"row {i}") for i in range(40)]
            for label in labels:
                label.pack()
            table = copyable_table(ttk.Treeview(area.body, height=3))
            for i in range(20):
                table.insert("", "end", text=f"item {i}")
            table.pack()
            top.update()

            def push(under, sequence, delta):   # the event as Tk hands it to the shared part, pointer over `under`
                event = SimpleNamespace(widget=SimpleNamespace(winfo_containing=lambda x, y: under),
                                        x_root=0, y_root=0, delta=delta)
                finger_scroll.shared_scroll._handle(sequence, event)
                top.update()

            push(labels[0], "<MouseWheel>", -120)                 # one wheel notch down
            after_wheel = area.canvas.canvasy(0)
            self.assertGreater(after_wheel, 0)
            push(labels[1], "<TouchpadScroll>", -50 & 0xFFFF)      # fingers 50 px down
            after_pad = area.canvas.canvasy(0)
            self.assertGreater(after_pad, after_wheel)
            push(table, "<MouseWheel>", -120)
            push(table, "<TouchpadScroll>", -50 & 0xFFFF)
            self.assertEqual(area.canvas.canvasy(0), after_pad)   # the table's own scrolling, not the area's
        finally:
            top.destroy()


if __name__ == "__main__":
    unittest.main()
