"""The guard that keeps development scripts to logs inside the workspace (tools/workspace_logs.py): made-up folders."""

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import inbox_check, shop_check
from tools import workspace_logs as wl

# What would reach the game's own logs or the saved ones without the guard.
AROUND_THE_GUARD = re.compile(r"all_logs|find_logs|(?<!test_)log_archive|game_log_folders|Applications/Hearthstone|expanduser|Path\.home")


def around_the_guard(folder):
    return [path.name for path in sorted(Path(folder).glob("*.py")) if AROUND_THE_GUARD.search(path.read_text("utf-8"))]


class GuardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.root, self.outside = base / "work", base / "work-not"   # a name that starts the same
        for made in (self.root / "inbox" / "Session_1", self.outside / "Session_2"):
            made.mkdir(parents=True)
            (made / "Power.log").write_text("x")
        (self.root / "inbox" / "game.log").write_text("x")
        (self.root / "inbox" / ".hidden.log").write_text("x")
        patch = mock.patch.object(wl, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def link(self, where, target):
        try:
            os.symlink(target, where, target_is_directory=(where.parent / target).is_dir())
        except OSError:
            self.skipTest("links can't be made here")

    def refused(self, call):
        """Runs the call; it must stop with the message, without having looked at anything outside."""
        seen = []
        watched = {name: (lambda real: lambda path, *a, **k: (seen.append(str(path)), real(path, *a, **k))[1])(getattr(os, name))
                   for name in ("listdir", "readlink", "lstat", "stat")}
        with mock.patch.multiple(os, **watched), self.assertRaisesRegex(SystemExit, "outside the workspace"):
            call()
        self.assertEqual([path for path in seen if path.startswith(str(self.outside))], [])

    def test_logs_inside_are_found_by_name(self):
        """Catches: a log or a session folder missed, a hidden file read, or the option left among the arguments."""
        inbox = self.root / "inbox"
        argv = ["script", "--logs", str(inbox), "other"]
        logs = wl.logs_for(argv)
        self.assertEqual([wl.log_name(p) for p in logs], ["game", "Session_1"])
        self.assertEqual(argv, ["script", "other"])
        self.assertEqual(wl.one_log(logs, "_1"), inbox / "Session_1" / "Power.log")
        with self.assertRaisesRegex(SystemExit, "2 logs match"):
            wl.one_log(logs, "")

    def test_a_folder_outside_is_refused_before_it_is_looked_at(self):
        """Catches: an outside folder opened, listed or looked up first, also by "..", or one whose name starts like ours."""
        for path in (self.outside, self.root / ".." / "work-not", self.root.parent):
            for call in (lambda: wl.game_logs(path), lambda: wl.logs_for(["s", "--logs", str(path)]),
                         lambda: inbox_check.main(["--inbox", str(path)]), lambda: shop_check.main(["--inbox", str(path)])):
                self.refused(call)

    def test_links_out_are_refused_and_links_within_followed(self):
        """Catches: a link to an outside folder or log followed, at any depth or through a second link."""
        self.link(self.root / "out", self.outside)
        self.link(self.root / "again", "out")
        for path in ("out", "again", "out/Session_2"):
            self.refused(lambda: wl.game_logs(self.root / path))
        self.link(self.root / "near", "inbox")
        self.assertEqual(len(wl.game_logs(self.root / "near")), 2)
        self.link(self.root / "inbox" / "b.log", self.outside / "Session_2" / "Power.log")
        self.refused(lambda: wl.game_logs(self.root / "inbox"))
        self.refused(lambda: inbox_check.inbox_files(self.root / "inbox"))

    def test_links_in_a_circle_stop(self):
        self.link(self.root / "a", "b")
        self.link(self.root / "b", "a")
        with self.assertRaisesRegex(SystemExit, "too many links"):
            wl.inside(self.root / "a")

    def test_no_script_goes_around_the_guard(self):
        """Catches: a script in tools/ that takes logs from the game's folder or the saved ones itself."""
        self.assertEqual(around_the_guard(Path(wl.__file__).parent), [])


if __name__ == "__main__":
    unittest.main()
