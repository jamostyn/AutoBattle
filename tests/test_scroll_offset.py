"""Scrolling follows the fingers (workspace rule): the scroll maths every list uses, with no window."""

import unittest

from autobattle import scroll_offset as so


class ScrollTests(unittest.TestCase):
    def test_many_small_pushes_past_the_top_never_move_it_back_and_forth(self):
        """Catches (owner: "two-finger scroll up at the top jitters up and down"): leftover scroll kept
        past an end, so the view bounces when the fingers keep going or turn round."""
        offset = so.Offset()
        seen = []
        for _ in range(200):                          # a trackpad: many small deltas, upward, at the top
            offset.move(-0.4, 5000, 600)
            seen.append(offset.top)
        self.assertEqual(set(seen), {0.0})
        self.assertTrue(offset.move(3, 5000, 600))   # turning round moves at once, by exactly the fingers
        self.assertEqual(offset.top, 3)
        offset.go_to(4400, 5000, 600)
        self.assertFalse(offset.move(50, 5000, 600))  # past the bottom: nothing changes, nothing is drawn
        self.assertEqual(offset.top, 4400)
        self.assertFalse(offset.move(0, 5000, 600))   # a delta of 0 does nothing
        self.assertFalse(so.Offset().move(10, 300, 600))   # a list shorter than the view never moves

    def test_the_unit_comes_from_the_tk_version_not_the_size_of_the_delta(self):
        """Catches: a fine Tk 9 wheel delta taken for whole lines (a jump), or a Tk 8.6 Mac delta for a
        120-per-notch one (no movement)."""
        self.assertEqual(so.wheel_pixels(120, 9.0, mac=True), -so.NOTCH_PX)
        self.assertEqual(so.wheel_pixels(-12, 9.0, mac=False), so.NOTCH_PX / 10)
        self.assertEqual(so.wheel_pixels(1, 8.6, mac=True), -so.LINE_PX)
        self.assertEqual(so.wheel_pixels(120, 8.6, mac=False), -so.NOTCH_PX)
        self.assertEqual((so.wheel_pixels(0, 8.6, False, button=4), so.wheel_pixels(0, 8.6, False, button=5)),
                         (-so.NOTCH_PX, so.NOTCH_PX))
        self.assertEqual(so.touchpad_pixels((5 << 16) | (-7 & 0xFFFF)), 7)   # x part ignored, y signed
