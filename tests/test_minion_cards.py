"""The Minions tab's card view: the layout numbers and text fitting (no window), the view and the
tab's Cards | Table switch (window; skipped in the sandbox). Made-up minions only."""

import sys
import subprocess
import unittest

from autobattle import minion_cards as mc
from autobattle.card_file import CardInfo
from autobattle.gui.minions_tab import CARDS, TABLE, MinionsTab
from .helpers import FakePrompts, mk
from .test_gui import WindowCase

CHARS = lambda text: len(text) * 7   # a stand-in for measuring text


class LayoutTests(unittest.TestCase):
    def test_columns_follow_the_width_and_never_drop_below_one(self):
        """Catches: no column in a narrow window, or cards cut off at the right edge."""
        self.assertEqual([mc.columns(w) for w in (1, 267, 268, 540, 1000)], [1, 1, 1, 2, 3])
        self.assertLessEqual(mc.columns(1000) * mc.CELL_W, 1000)

    def test_a_click_finds_its_card_and_not_the_gap_or_the_space_after_the_last(self):
        """Catches: a click in a gap or past the end selecting a card, or being off by a row."""
        cols = 2
        self.assertEqual(mc.index_at(5, 5, cols, 3), 0)
        self.assertEqual(mc.index_at(mc.CELL_W + 5, 5, cols, 3), 1)
        self.assertEqual(mc.index_at(5, mc.CELL_H + 5, cols, 3), 2)
        self.assertIsNone(mc.index_at(mc.CARD_W + 2, 5, cols, 3))        # the gap
        self.assertIsNone(mc.index_at(mc.CELL_W + 5, mc.CELL_H + 5, cols, 3))   # no 4th card
        self.assertIsNone(mc.index_at(-1, 5, cols, 3))

    def test_only_nearby_rows_are_drawn_however_long_the_list(self):
        """Catches: drawing every card (slow scrolling in a list of thousands)."""
        first, last = mc.visible_range(top=mc.CELL_H * 1000, height=500, cols=3, count=4500)
        self.assertLessEqual(last - first + 1, 3 * 7)
        self.assertEqual(mc.visible_range(0, 500, 3, 0), (0, -1))
        self.assertEqual(mc.visible_range(0, 500, 3, 2), (0, 1))

    def test_scrolling_to_a_card_moves_as_little_as_possible(self):
        """Catches: a key press jumping the list, or leaving the selected card half out of view."""
        cols = 2
        self.assertEqual(mc.top_to_show(0, 0, 400, cols), 0)
        self.assertEqual(mc.top_to_show(2, 0, 400, cols), 0)        # row 1 ends at 308, inside 400
        self.assertEqual(mc.top_to_show(6, 0, 400, cols), 3 * mc.CELL_H + mc.CARD_H - 400)
        self.assertEqual(mc.top_to_show(0, 900, 400, cols), 0)

    def test_keys_move_the_selection_inside_the_list(self):
        """Catches: arrow keys leaving the list, Up/Down not moving a whole row."""
        self.assertEqual(mc.move(None, "Down", 3, 10, 2), 0)
        self.assertEqual(mc.move(4, "Right", 3, 10, 2), 5)
        self.assertEqual(mc.move(4, "Down", 3, 10, 2), 7)
        self.assertEqual(mc.move(9, "Down", 3, 10, 2), 9)
        self.assertEqual(mc.move(1, "Left", 3, 10, 2), 0)
        self.assertEqual(mc.move(0, "Left", 3, 10, 2), 0)
        self.assertEqual(mc.move(4, "Next", 3, 10, 2), 9)
        self.assertEqual((mc.move(4, "Home", 3, 10, 2), mc.move(4, "End", 3, 10, 2)), (0, 9))
        self.assertIsNone(mc.move(None, "Down", 3, 0, 2))

    def test_no_window_code_is_loaded(self):
        """Catches: tkinter creeping into the layout part (it must run and be tested with no window)."""
        code = "import sys, autobattle.minion_cards; sys.exit('tkinter' in sys.modules)"
        self.assertEqual(subprocess.run([sys.executable, "-c", code]).returncode, 0)


class TextTests(unittest.TestCase):
    def test_text_that_fits_is_unchanged_and_long_text_ends_in_an_ellipsis_within_the_lines(self):
        """Catches: text running past the card's edge or past its last line, or cut with no sign."""
        self.assertEqual(mc.wrap("two words", CHARS, 150, 4), ["two words"])
        self.assertEqual(mc.wrap("", CHARS, 150, 4), [])
        lines = mc.wrap("word " * 80, CHARS, 150, 4)
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[-1].endswith("…"))
        self.assertTrue(all(CHARS(line) <= 150 for line in lines))

    def test_one_word_wider_than_the_line_is_cut(self):
        """Catches: a very long word pushing out of the card."""
        lines = mc.wrap("x" * 100, CHARS, 150, 4)
        self.assertEqual(len(lines), 1)
        self.assertLessEqual(CHARS(lines[0]), 150)
        self.assertEqual(mc.clip("short", CHARS, 150), "short")

    def test_the_face_uses_card_text_or_else_writes_the_effects(self):
        """Catches: markup left in the card text, or a custom minion's card showing no text."""
        info = CardInfo("X_1", "Made Up", "MINION", 2, 2, 2, [], [], "[x]<b>Taunt</b>\nGive +1 Attack.", False)
        minion = mk("Made Up", 2, 3, tier=2, keywords=["taunt"], types=["Beast"])
        face = mc.face(minion, info)
        self.assertEqual((face.text, face.types, face.attack, face.health), ("Taunt Give +1 Attack.", "Beast", 2, 3))
        self.assertEqual(mc.face(mk("Own", 1, 1), None).text, "")

    def test_each_tier_has_its_own_colour(self):
        """Catches: two tiers with the same badge colour."""
        self.assertEqual(len({mc.tier_colour(t) for t in range(1, 8)}), 7)


class FakeArt:
    def __init__(self):
        self.asked = []

    def image(self, card_id, kind, master, height=None, crop=None):
        self.asked.append(card_id)

    def collect(self, master):
        return False

    def stop(self):
        pass


class CardsInTheTabTests(WindowCase):
    def make_tab(self, cards=None):
        self.art = FakeArt()
        return MinionsTab(self.holder, self.library, FakePrompts(), dialog=self.dialog,
                          cards=lambda: cards or {}, art=self.art)

    def test_cards_are_the_default_and_the_switch_shows_the_table(self):
        """Catches: the table still being the main view, or the switch showing both or neither."""
        self.seed(mk("Ant", 1, 1), mk("Bee", 2, 2))
        tab = self.make_tab()
        self.assertEqual(tab.view.get(), CARDS)
        self.assertEqual(tab.cards_view.winfo_manager(), "pack")
        self.assertEqual(tab.table_frame.winfo_manager(), "")
        tab.view.set(TABLE)
        tab._show_view()
        self.assertEqual((tab.cards_view.winfo_manager(), tab.table_frame.winfo_manager()), ("", "pack"))

    def test_the_cards_follow_the_filter_and_a_click_selects_for_the_buttons(self):
        """Catches: the filter not reaching the cards, or a click not being what Edit/Copy/Delete act on."""
        self.seed(mk("Ant", 1, 1), mk("Bee", 2, 2, tier=2))
        tab = self.make_tab()
        self.assertEqual([m.name for m in tab.cards_view.items], ["Ant", "Bee"])
        tab.filter.tier.set("2")
        self.assertEqual([m.name for m in tab.cards_view.items], ["Bee"])
        tab.cards_view.on_select("Bee")
        self.assertEqual((tab.selected().name, tab.cards_view.selected), ("Bee", "Bee"))
        tab.filter.tier.set("1")     # the selected minion is filtered out: nothing stays selected
        self.assertEqual(tab.table.selection(), ())
        self.assertIsNone(tab.cards_view.selected)

    def test_a_catalog_minion_asks_for_its_picture_and_a_custom_one_does_not(self):
        """Catches: pictures asked for custom minions, or never asked for catalog ones."""
        self.seed(mk("Own", 1, 1))
        self.library.put_minion(mk("Cat", 2, 2))
        self.library.catalog = {"Cat"}
        self.library.card_ids["X_1"] = "Cat"
        tab = self.make_tab({"X_1": CardInfo("X_1", "Cat", "MINION", 1, 2, 2, [], [], "Hello.", False)})
        tab.cards_view.canvas.configure(width=600, height=400)
        tab.update()                 # a real screen draws once by itself when the size is set (the loader caches)
        self.art.asked.clear()
        tab.cards_view._draw()
        self.assertEqual(self.art.asked, ["X_1"])
        self.assertEqual(tab.cards_view._lines["Cat"][4], ["Hello."])
