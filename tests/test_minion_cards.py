"""The Minions tab's card view: the grid, one card's shapes and text fitting, what a card says and what
Copy gives (no window), the view and the tab's Cards | Table switch (window; skipped in the sandbox).
Made-up minions only."""

import sys
import subprocess
import unittest

from autobattle import card_face as cf, minion_cards as mc
from autobattle.card_art import scale_fraction
from autobattle.card_file import CardInfo
from autobattle.gui.minions_tab import CARDS, TABLE, MinionsTab
from .helpers import FakePrompts, mk
from .test_gui import WindowCase

CHARS = lambda text: len(text) * 7                       # a stand-in for measuring text
SIZED = lambda text, size, bold=False: len(text) * size * 0.55


def info(card_id, name, text="", races=(), golden=False):
    return CardInfo(card_id, name, "MINION", 1, 1, 1, list(races), [], text, golden)


class GridTests(unittest.TestCase):
    def test_whole_rows_fill_the_view_and_cards_keep_the_game_shape(self):
        """Catches (owner's screenshot): a row cut in half at the bottom of the view, or cards that are
        not card-shaped."""
        for width, height in ((1418, 645), (1186, 500), (900, 380), (2000, 1300)):
            grid = mc.grid(width, height, [1] * 50)
            self.assertEqual(height // grid.row_h * grid.row_h, height - height % grid.row_h)
            self.assertLess(height % grid.row_h, grid.row_h // 10, (width, height))   # no part-row left over
            self.assertAlmostEqual(grid.card_w / grid.card_h, cf.RATIO, delta=0.01)
            self.assertGreaterEqual(grid.cols, 3)
            self.assertLessEqual(grid.left * 2 + grid.cols * grid.card_w + (grid.cols - 1) * grid.hgap, width)

    def test_a_tiny_or_narrow_view_still_shows_one_whole_card(self):
        """Catches: a card taller or wider than the view (cut whatever the scroll)."""
        grid = mc.grid(300, 200, [1, 1])
        self.assertLessEqual(mc.BAND + grid.card_h + mc.GAP, 200 + mc.GAP)
        narrow = mc.grid(120, 900, [1])
        self.assertLessEqual(narrow.card_w, 120)

    def test_each_tier_starts_a_row_with_its_heading(self):
        """Catches: two tiers mixed in one row, or a tier with no heading saying which it is."""
        grid = mc.grid(700, 400, [1, 1, 1, 1, 2, 3, 3])
        cols = grid.cols
        self.assertEqual([tier for tier, _ in grid.rows][:1], [1])
        self.assertTrue(all(len({[1, 1, 1, 1, 2, 3, 3][i] for i in members}) == 1 for _, members in grid.rows))
        self.assertEqual(sorted(grid.starts.values()), [(1, 4), (2, 1), (3, 2)])
        self.assertEqual(grid.band_shapes(0, 700)[0].text, "Tier 1  ·  4 minions")
        if cols < 4:
            self.assertEqual(grid.band_shapes(1, 700), [])       # a tier's second row: no heading again

    def test_a_click_finds_its_card_and_not_the_gap_the_band_or_past_the_last(self):
        """Catches: a click in a gap or on a heading selecting a card, or being off by a row."""
        grid = mc.grid(700, 400, [1, 1, 1, 2])
        x, y = grid.origin(0)
        self.assertEqual(grid.index_at(x + 5, y + 5), 0)
        self.assertEqual(grid.index_at(*grid.origin(1)), 1)
        self.assertIsNone(grid.index_at(x + 5, y - 3))                       # the band above
        self.assertIsNone(grid.index_at(x + grid.card_w + 1, y + 5))         # the gap
        last_x, last_y = grid.origin(3)
        self.assertIsNone(grid.index_at(last_x + grid.cell_w + 5, last_y + 5))   # nothing after the last card

    def test_only_nearby_rows_are_drawn_however_long_the_list(self):
        """Catches: drawing every card (slow scrolling in a list of thousands)."""
        grid = mc.grid(1000, 600, [1] * 4500)
        first, last = grid.visible_rows(grid.row_h * 500, 600)
        self.assertLessEqual(last - first + 1, 6)
        self.assertEqual(mc.grid(1000, 600, []).visible_rows(0, 600), (0, -1))

    def test_scrolling_to_a_card_stops_at_a_row_start_and_moves_as_little_as_possible(self):
        """Catches: a key press jumping the list, or leaving the selected card half out of view."""
        grid = mc.grid(700, 600, [1] * 60)
        fully = 600 // grid.row_h
        self.assertEqual(grid.top_to_show(0, 0, 600), 0)
        far = grid.cols * (fully + 2)
        top = grid.top_to_show(far, 0, 600)
        self.assertEqual(top % grid.row_h, 0)
        self.assertLessEqual(grid.origin(far)[1] + grid.card_h, top + 600)
        self.assertEqual(grid.top_to_show(0, top, 600), 0)

    def test_the_last_scroll_position_is_a_whole_row(self):
        """Catches: the end of the list leaving a part-row at the top (the scroll region not a row multiple)."""
        grid = mc.grid(700, 610, [1] * 60)
        fully = 610 // grid.row_h
        self.assertEqual((grid.total_height() - 610) % grid.row_h, 0)
        self.assertEqual(grid.total_height() - 610, (len(grid.rows) - fully) * grid.row_h)

    def test_keys_move_the_selection_inside_the_list_and_down_keeps_the_column(self):
        """Catches: arrow keys leaving the list, or Down landing in the wrong column after a short tier row."""
        grid = mc.grid(700, 400, [1] * 5 + [2] * 5)
        cols = grid.cols
        self.assertEqual(grid.move(None, "Down", 2), 0)
        self.assertEqual(grid.move(0, "Right", 2), 1)
        self.assertEqual(grid.move(0, "Left", 2), 0)
        self.assertEqual(grid.move(0, "Down", 2), cols if cols < 5 else 5)
        self.assertEqual((grid.move(4, "Home", 2), grid.move(4, "End", 2)), (0, 9))
        self.assertIsNone(mc.grid(700, 400, []).move(None, "Down", 2))

    def test_the_tab_list_is_by_tier_and_hides_golden_and_old_copies(self):
        """Catches: the list not sorted by tier (headings in the wrong place) or the filters lost in the move."""
        class Lib:
            minions = {m.name: m for m in (mk("Bee", 1, 1, tier=2), mk("Ant", 1, 1, tier=3), mk("Cat", 1, 1),
                                           mk("Cat (golden)", 2, 2), mk("Cat (OLD_1)", 1, 1))}
            catalog_golden, catalog_copies = {"Cat (golden)"}, {"Cat (OLD_1)"}
        self.assertEqual([m.name for m in mc.listed(Lib)], ["Cat", "Bee", "Ant"])
        self.assertEqual(len(mc.listed(Lib, golden=True, copies=True)), 5)
        self.assertEqual([m.name for m in mc.listed(Lib, search="b", tier=2)], ["Bee"])

    def test_no_window_code_is_loaded(self):
        """Catches: tkinter creeping into the layout parts (they must run and be tested with no window)."""
        code = "import sys, autobattle.minion_cards, autobattle.card_face, autobattle.copy_text; sys.exit('tkinter' in sys.modules)"
        self.assertEqual(subprocess.run([sys.executable, "-c", code]).returncode, 0)


class CardFaceTests(unittest.TestCase):
    def shapes(self, face, w=200, h=278):
        return cf.card_shapes(face, 10, 20, w, h, SIZED, "X_1", "Loading picture")

    def test_every_part_is_inside_the_card_and_in_the_game_order(self):
        """Catches: a part drawn outside its card (over the next one), or the parts out of the card's order:
        stars above the art, then the name, the text, the type, the stats at the bottom."""
        face = mc.Face("Made Up", 3, 4, 5, "Beast", "Made-up text.")
        shapes, whole = self.shapes(face)
        self.assertTrue(whole)
        for shape in shapes:
            xs, ys = shape.coords[0::2], shape.coords[1::2]
            self.assertTrue(min(xs) >= 10 - 6 and max(xs) <= 210 + 6, shape)
            self.assertTrue(min(ys) >= 20 - 6 and max(ys) <= 298 + 6, shape)
        texts = {s.text: s.coords[1] for s in shapes if s.kind == "text"}
        art = next(s for s in shapes if s.kind == "art").coords
        self.assertLess(art[1], texts["Made Up"])
        self.assertLess(texts["Made Up"], texts["Made-up text."])
        self.assertLess(texts["Made-up text."], texts["Beast"])
        self.assertGreater(texts["4"], texts["Made-up text."])
        attack = next(s for s in shapes if s.kind == "text" and s.text == "4")
        health = next(s for s in shapes if s.kind == "text" and s.text == "5")
        self.assertLess(attack.coords[0], 110)          # attack bottom-left, health bottom-right
        self.assertGreater(health.coords[0], 110)

    def test_the_tier_is_that_many_stars(self):
        """Catches: a tier shown as a bare number, or the wrong count of stars."""
        for tier in (1, 4, 7):
            stars = [s for s in cf.tier_shapes(tier, 100, 0, 20, 200) if s.fill == cf.STAR]
            self.assertEqual(len(stars), tier)

    def test_long_text_shrinks_then_is_cut_and_says_so(self):
        """Catches: text running out of the text box, or cut with no sign (the full text is then on hover)."""
        long = mc.Face("Made Up", 1, 1, 1, "", "word " * 120)
        shapes, whole = self.shapes(long)
        self.assertFalse(whole)
        lines = [s for s in shapes if s.kind == "text" and "word" in s.text]
        self.assertTrue(lines[-1].text.endswith("…"))
        top, bottom = 20 + cf.TEXT_BOX[0] * 278, 20 + cf.TEXT_BOX[1] * 278
        self.assertTrue(all(top <= s.coords[1] <= bottom for s in lines))

    def test_no_type_means_no_type_plate_and_golden_says_golden(self):
        """Catches: an empty plate on a card without a type, or golden shown by colour alone."""
        plain = [s.text for s in self.shapes(mc.Face("A", 1, 1, 1, "", ""))[0] if s.kind == "text"]
        self.assertEqual(sorted(plain), ["1", "1", "A"])
        golden = [s.text for s in self.shapes(mc.Face("A", 1, 2, 2, "Beast", "", golden=True))[0] if s.kind == "text"]
        self.assertIn("Golden · Beast", golden)

    def test_a_line_break_in_the_text_starts_a_new_line(self):
        """Catches: two keywords run together on one line ("Taunt Divine Shield")."""
        self.assertEqual(cf.wrap("Taunt\nDivine Shield", CHARS, 300, 4), ["Taunt", "Divine Shield"])
        lines = cf.wrap("word " * 80, CHARS, 150, 4)
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[-1].endswith("…"))
        self.assertEqual(cf.wrap("x" * 100, CHARS, 150, 4)[0][-1], "…")

    def test_art_is_scaled_to_just_cover_its_oval(self):
        """Catches: art smaller than its oval (a gap inside the frame) or far bigger (cut off)."""
        for target in (60, 101, 143, 152, 200, 300):
            zoom, shrink = scale_fraction(152, target)
            self.assertGreaterEqual(152 * zoom / shrink, target)
            self.assertLess(152 * zoom / shrink, target * 1.08, target)


class FaceTests(unittest.TestCase):
    def test_keywords_are_said_once_and_line_breaks_stay(self):
        """Catches (owner's screenshot): a keyword printed twice, or keyword lines run together."""
        card = info("X_1", "Made Up", "<b>Taunt</b>\n<b>Divine Shield</b>")
        face = mc.face(mk("Made Up", 2, 3, keywords=["taunt", "divine_shield"], types=["Beast"]), card)
        self.assertEqual(face.text, "Taunt\nDivine Shield")
        own = mc.face(mk("Own", 1, 1, keywords=["taunt"]), None)
        self.assertEqual((own.text, own.note), ("Taunt.", mc.YOUR_MINION))

    def test_fixed_layout_text_joins_but_keeps_a_keyword_line(self):
        """Catches: "[x]" text broken at the game's own line ends, or its keyword run into the sentence."""
        self.assertEqual(mc.card_text("[x]<b>Reborn</b>\nCan do a made-up\nthing."), "Reborn\nCan do a made-up thing.")

    def test_names_ids_and_all_types(self):
        """Catches: a card id printed in the banner, an id shown when no other card has the name, or an
        all-types minion listing every type."""
        face = mc.face(mk("Twin (FAKE_B2)", 1, 1, types=["Beast", "Mech"]), info("FAKE_B2", "Twin", races=["ALL"]))
        self.assertEqual((face.name, face.note, face.types), ("Twin", "FAKE_B2", "All"))
        golden = mc.face(mk("Twin (golden)", 2, 2), info("FAKE_G", "Twin", golden=True))
        self.assertEqual((golden.name, golden.golden, golden.note), ("Twin", True, ""))
        alone, pair_a, pair_b = mc.without_needless_notes([
            mc.Face("Solo", 1, 1, 1, "", "", note="FAKE_S"), mc.Face("Pair", 1, 1, 1, "", "", note="FAKE_P1"),
            mc.Face("Pair", 1, 1, 1, "", "", note="FAKE_P2")])
        self.assertEqual((alone.note, pair_a.note, pair_b.note), ("", "FAKE_P1", "FAKE_P2"))

    def test_copy_gives_everything_the_card_shows_uncut(self):
        """Catches: Copy missing the stats or tier, or giving the cut text."""
        text = mc.copy_text(mc.Face("Made Up", 3, 4, 5, "Beast", "word " * 60, golden=True))
        self.assertTrue(text.startswith("Made Up (golden)\nTier 3 · Beast\n4 attack, 5 health\n"))
        self.assertIn(("word " * 60).strip(), text)


class FakeArt:
    def __init__(self):
        self.asked, self.failed, self.pending = [], {}, 0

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
        """Catches: the filter not reaching the cards, a click not being what Edit/Copy/Delete act on, or
        those buttons looking usable with nothing selected."""
        self.seed(mk("Ant", 1, 1), mk("Bee", 2, 2, tier=2))
        tab = self.make_tab()
        self.assertTrue(all(b.instate(["disabled"]) for b in tab.chosen_buttons))
        self.assertEqual([m.name for m in tab.cards_view.items], ["Ant", "Bee"])
        tab.filter.tier.set("2")
        self.assertEqual([m.name for m in tab.cards_view.items], ["Bee"])
        tab.cards_view.on_select("Bee")
        self.assertEqual((tab.selected().name, tab.cards_view.selected), ("Bee", "Bee"))
        self.assertFalse(any(b.instate(["disabled"]) for b in tab.chosen_buttons))
        tab.filter.tier.set("1")     # the selected minion is filtered out: nothing stays selected
        self.assertEqual(tab.table.selection(), ())
        self.assertIsNone(tab.cards_view.selected)
        self.assertTrue(all(b.instate(["disabled"]) for b in tab.chosen_buttons))

    def test_a_catalog_minion_asks_for_its_picture_and_copy_gives_its_card(self):
        """Catches: pictures asked for custom minions or never for catalog ones; Copy giving nothing."""
        self.seed(mk("Own", 1, 1))
        self.library.put_minion(mk("Cat", 2, 2))
        self.library.catalog = {"Cat"}
        self.library.card_ids["X_1"] = "Cat"
        tab = self.make_tab({"X_1": info("X_1", "Cat", "Hello.")})
        tab.cards_view.canvas.configure(width=900, height=400)
        tab.update()                 # a real screen draws once by itself when the size is set
        self.art.asked.clear()
        tab.cards_view._draw()
        self.assertEqual(self.art.asked, ["X_1"])
        tab.cards_view.on_select("Cat")
        self.assertIn("Hello.", tab.cards_view._copy_text_at(None, None))
