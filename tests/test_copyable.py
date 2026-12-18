"""Every shown text can be copied: the words copy actions give and the line counts (no window), and the
copyable pieces themselves (window; skipped in the sandbox). Made-up text only."""

import inspect
import tkinter as tk
import unittest
from unittest import mock
from tkinter import ttk

from autobattle import compat, copy_text
from autobattle.gui import copyable
from .helpers import make_real
from .test_gui import WindowCase

CHARS = lambda text: len(text) * 7


class CopyTextTests(unittest.TestCase):
    def test_tables_copy_as_a_table_with_tab_separated_text_beside_it(self):
        """Catches: copied rows that don't paste into a spreadsheet, headings lost on Copy whole table, or a table
        that pastes into a document as loose text (no HTML / RTF version), or a format choice ignored."""
        copy = copy_text.table_copy(["Name", "Tier"], [("Ant", 1), ("Bee", 2)])
        self.assertEqual(copy["plain"], "Name\tTier\nAnt\t1\nBee\t2")
        self.assertIn("<th", copy["html"])
        self.assertIn("Bee", copy["html"])
        self.assertIn("\\trowd", copy["rtf"])
        self.assertEqual(copy_text.table_copy(None, [("Ant", 1)])["plain"], "Ant\t1")
        self.assertNotIn("<th", copy_text.table_copy(None, [("Ant", 1)])["html"])
        plain = copy_text.table_copy(["Name"], [("Ant",)], "plain")
        self.assertEqual((plain["html"], plain["rtf"]), (None, None))

    def test_wrapped_lines_are_counted_like_a_text_area_wraps(self):
        """Catches: a selectable status line one line too short (its last line hidden) or too tall."""
        self.assertEqual(copy_text.wrapped_line_count("", CHARS, 70), 1)
        self.assertEqual(copy_text.wrapped_line_count("ab cd ef", CHARS, 35), 2)     # "ab cd" / "ef"
        self.assertEqual(copy_text.wrapped_line_count("one\ntwo", CHARS, 700), 2)
        self.assertEqual(copy_text.wrapped_line_count("x" * 30, CHARS, 70), 3)       # one long word breaks

    def test_drawn_text_reads_top_to_bottom_then_left_to_right(self):
        """Catches: Copy all text from a drawing giving its words scrambled."""
        items = [(50, 10, "right"), (5, 11, "left"), (5, 40, "below"), (9, 0, "")]
        self.assertEqual(copy_text.canvas_texts(items), "left  right\nbelow")

    def test_message_windows_fit_short_texts_and_scroll_long_ones(self):
        """Catches: a one-line error in a huge window, or a long traceback making the window taller than the screen."""
        low, high = copy_text.MESSAGE_LINES
        self.assertEqual(copy_text.message_lines("short"), low)
        self.assertEqual(copy_text.message_lines("line\n" * 200), high)

    def test_right_click_events_per_platform(self):
        """Catches: no right-click Copy on a Mac (Button-2 / Ctrl-click) or the middle button copying on Windows."""
        self.assertIn("<Control-Button-1>", compat.context_clicks(mac=True))
        self.assertEqual(compat.context_clicks(mac=False), ("<Button-3>",))


class CopyableWindowTests(WindowCase):
    def test_read_only_text_can_be_selected_and_copied_but_not_typed_into(self):
        """Catches (owner: "its not letting me copy text from an error log"): read-only text that can't be
        copied, or copying that makes it editable."""
        text = copyable.read_only_text(self.holder, height=3, width=30)
        copyable.set_text(text, "made-up error line")
        text.insert("end", " typed")                      # a disabled text refuses typing
        self.assertEqual(text.get("1.0", "end-1c"), "made-up error line")
        text.tag_add("sel", "1.0", "1.4")
        self.assertEqual(copyable.selected_or_all(text), "made")
        text.event_generate("<<Copy>>")
        self.assertEqual(self.root.clipboard_get(), "made")

    def test_a_selectable_label_shows_its_variable_and_grows_with_it(self):
        """Catches: a status line that stops following its text, or a long error cut to one line."""
        var = tk.StringVar(master=self.root, value="short")
        line = copyable.SelectableText(self.holder, textvariable=var, wraplength=120)
        self.assertEqual((line.cget("text"), int(line.cget("height"))), ("short", 1))
        var.set("a made-up problem that is long enough to need several lines here")
        self.assertGreater(int(line.cget("height")), 1)
        line.configure(text="set directly")
        self.assertEqual(line.get("1.0", "end-1c"), "set directly")

    def test_a_status_line_gets_a_copy_button_only_while_it_says_something(self):
        """Catches: no Copy button beside an error line, or an empty Copy button beside nothing."""
        var = tk.StringVar(master=self.root, value="")
        status = copyable.CopyableStatus(self.holder, textvariable=var, wraplength=300)
        self.assertEqual(status.button.winfo_manager(), "")
        var.set("Could not load the made-up list.")
        self.assertEqual(status.button.winfo_manager(), "pack")
        status.button.invoke()
        self.assertEqual(self.root.clipboard_get(), "Could not load the made-up list.")

    def test_a_message_window_shows_copyable_text_and_a_copy_button(self):
        """Catches: an error pop-up whose text can't be selected, or no Copy button on it."""
        window = copyable.show_message(self.root, "Problem", "made-up failure\nline two", wait=False)
        self.addCleanup(window.destroy)
        content = window.content
        self.assertEqual(content.text.get("1.0", "end-1c"), "made-up failure\nline two")
        self.assertEqual(str(content.text.cget("state")), "disabled")
        content.copy()
        self.assertEqual(self.root.clipboard_get(), "made-up failure\nline two")

    def test_a_table_copies_as_a_table_and_says_so(self):
        """Catches: Cmd/Ctrl+C or Copy whole table copying nothing, a table copied without its formatted
        versions, no "Copied" note, or nothing on the clipboard when the formatted copy fails. The system
        clipboard itself is the edge (stood in for here; tests.test_clipboard writes the real one on GitHub)."""
        written, notes = [], []
        real = inspect.signature(compat.write_clipboard)

        def write(*args, **options):
            real.bind(*args, **options)            # the stand-in takes exactly the real call
            written.append(real.bind(*args, **options).arguments)
            options["on_done"](self.ok)
        self.ok = True
        patcher = mock.patch.object(compat, "write_clipboard", write)
        patcher.start()
        self.addCleanup(patcher.stop)
        copyable.tell_copies_to(notes.append)
        self.addCleanup(copyable.tell_copies_to, None)
        table = ttk.Treeview(self.holder, columns=("a", "b"), show="headings")
        table.heading("a", text="Name")
        copyable.copyable_table(table)
        table.insert("", "end", iid="r1", values=("Ant", "1"))
        table.pack()
        make_real(table)         # else Tk 9 drops the copy event it sends to a never-shown table
        table.selection_set("r1")
        self.root.update()           # shown and selected, as when a person presses the copy key
        table.event_generate("<<Copy>>")
        self.root.update()
        self.assertEqual(written[-1]["plain"], "Ant\t1")
        self.assertIn("<table", written[-1]["html"])
        table.copy_menu.invoke("Copy whole table")
        self.assertTrue(written[-1]["plain"].startswith("Name\t"))
        self.ok = False
        table.copy_menu.invoke("Copy whole table")
        self.assertEqual(self.root.clipboard_get(), written[-1]["plain"])
        self.assertEqual(notes, [copy_text.COPIED, copy_text.COPIED, copy_text.COPIED_PLAIN])
