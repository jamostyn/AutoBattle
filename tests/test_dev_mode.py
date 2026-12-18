"""Dev mode (``--dev``) and released mode: the app starts either way, released never needs a dev file, and the
dev part's own logic (no window). Made-up data only."""

import importlib.util
import unittest
from unittest import mock

from autobattle import entry
from autobattle.gui import app

HAS_DEV = importlib.util.find_spec(app.DEV_PART) is not None


class DevModeTests(unittest.TestCase):
    def test_dev_starts_the_window_with_dev_features_and_a_released_copy_runs_as_released(self):
        """Catches: --dev ignored (or opening released), or --dev on a released copy crashing at start."""
        with mock.patch.object(app, "main", return_value=0) as main:
            self.assertEqual(entry.run(["--dev"]), 0)
            entry.run([])
        self.assertEqual(main.call_args_list, [mock.call(dev=True), mock.call()])
        with mock.patch.object(app, "DEV_PART", "autobattle.gui.no_dev_part_here"):
            self.assertFalse(app.add_dev_features(None))

    @unittest.skipUnless(HAS_DEV, "a released copy has no dev features")
    def test_the_format_menu_goes_at_the_end_of_the_first_group(self):
        """Catches: the table format choice landing among the overlay entries (the File menu's second group)."""
        from autobattle.gui.dev_only import table_format
        self.assertEqual(table_format.menu_place(["command", "command", "separator", "command"]), 2)
        self.assertEqual(table_format.menu_place(["command"]), 1)


if __name__ == "__main__":
    unittest.main()
