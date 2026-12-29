"""Swapping in a downloaded version, rolling back, the helper and the notes, using made-up
"apps" (plain files and folders) in a temporary folder. Nothing here opens a window."""

import json
import os
import stat
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from autobattle import compat, release_install as ri, release_update as ru
from autobattle.updates import UpdateError
from tests.helpers import TempFolderCase


class Swapping(TempFolderCase):
    def make(self, name, text):
        path = self.tmp / name
        path.mkdir()
        (path / "version.txt").write_text(text, encoding="utf-8")
        return path

    def test_a_working_new_version_replaces_the_old_and_the_old_is_kept(self):
        """Catches: the old version being lost (no way back), or the new one not arriving."""
        old, new = self.make("App", "old"), self.make("Staged", "new")
        self.assertIsNone(ri.swap(old, new, lambda target: None))
        self.assertEqual((old / "version.txt").read_text(), "new")
        self.assertEqual((self.tmp / "App.previous" / "version.txt").read_text(), "old")
        self.assertTrue(new.exists())

    def test_a_new_version_that_fails_its_check_is_undone(self):
        """Catches: a broken update staying in place, leaving an app that can't open."""
        old, new = self.make("App", "old"), self.make("Staged", "broken")
        reason = ri.swap(old, new, lambda target: "it stopped with code 3")
        self.assertEqual(reason, "it stopped with code 3")
        self.assertEqual((old / "version.txt").read_text(), "old")
        self.assertFalse((self.tmp / "App.previous").exists())

    def test_a_copy_that_fails_halfway_is_undone(self):
        """Catches: a full disk or a locked file leaving half a new app in place."""
        old, new = self.make("App", "old"), self.make("Staged", "new")
        with mock.patch.object(ri, "copy_app", side_effect=OSError("disk full")):
            reason = ri.swap(old, new, lambda target: None)
        self.assertIn("disk full", reason)
        self.assertEqual((old / "version.txt").read_text(), "old")

    def test_a_single_file_program_swaps_the_same_way(self):
        """Catches: the Windows (one .exe) case being handled differently from the Mac folder."""
        old, new = self.tmp / "a.exe", self.tmp / "new.exe"
        old.write_text("old"), new.write_text("new")
        self.assertIsNone(ri.swap(old, new, lambda target: None))
        self.assertEqual(old.read_text(), "new")
        self.assertEqual((self.tmp / "a.exe.previous").read_text(), "old")

    def test_the_backup_of_the_version_before_is_replaced_not_piled_up(self):
        """Catches: backups of every past version filling the disk."""
        old, new = self.make("App", "v1"), self.make("Staged", "v2")
        ri.swap(old, new, lambda target: None)
        newer = self.make("Staged3", "v3")
        ri.swap(old, newer, lambda target: None)
        self.assertEqual((self.tmp / "App.previous" / "version.txt").read_text(), "v2")


class Helper(TempFolderCase):
    def setUp(self):
        super().setUp()
        self.target, self.staged = self.tmp / "App", self.tmp / "new" / "Staged"
        for folder, text in ((self.target, "old"), (self.staged, "new")):
            folder.mkdir(parents=True)
            (folder / "v.txt").write_text(text, encoding="utf-8")
        self.note = self.tmp / "note.json"
        ri.write_note(self.note, status="pending", version="0.2.0", news=["Fix a thing"])
        self.argv = ["--target", str(self.target), "--staged", str(self.staged),
                     "--wait-pid", "123", "--note", str(self.note)]

    def run_helper(self, passes, closed=True):
        relaunch = mock.Mock()
        with mock.patch.object(ri, "self_test", passes):
            code = ri.helper_main(self.argv, relaunch=relaunch, wait=lambda pid, t: closed)
        return code, relaunch

    def test_after_the_app_closes_the_new_version_goes_in_and_starts(self):
        """Catches: the update not happening, the app not coming back, or the note missing."""
        code, relaunch = self.run_helper(lambda app: None)
        self.assertEqual(code, 0)
        self.assertEqual((self.target / "v.txt").read_text(), "new")
        relaunch.assert_called_once_with(self.target)
        self.assertIn("Updated to version 0.2.0", ri.take_note(self.note))

    def test_a_failing_new_version_is_rolled_back_and_the_old_one_restarts(self):
        """Catches: the user left with a broken app, or no word on why the update didn't happen."""
        code, relaunch = self.run_helper(lambda app: "it didn't start")
        self.assertEqual(code, 1)
        self.assertEqual((self.target / "v.txt").read_text(), "old")
        relaunch.assert_called_once_with(self.target)
        text = ri.take_note(self.note, running="0.1.0")
        self.assertIn("didn't work and was undone", text)
        self.assertIn("still on version 0.1.0", text)
        self.assertIn("it didn't start", text)

    def test_an_old_app_that_cannot_be_moved_back_still_leaves_something_to_run_or_says_where(self):
        """Catches: a failed update leaving no app at all, because another program held the file at the
        moment the old one was being put back."""
        real = os.replace

        def held(source, target):
            if str(source).endswith(ri.BACKUP_SUFFIX):
                raise PermissionError("held")
            real(source, target)
        with mock.patch.object(compat.os, "replace", held):
            code, relaunch = self.run_helper(lambda app: "it didn't start")
            self.assertEqual((code, (self.target / "v.txt").read_text()), (1, "old"))
            relaunch.assert_called_once_with(self.target)

            copy, backup = ri.copy_app, self.tmp / "App.previous"

            def no_copy_back(source, target):
                if source == backup:
                    raise PermissionError("held")
                copy(source, target)
            with mock.patch.object(ri, "copy_app", no_copy_back):
                code, relaunch = self.run_helper(lambda app: "it didn't start")
        relaunch.assert_called_once_with(backup)
        self.assertEqual((backup / "v.txt").read_text(), "old")
        for text in (ri.take_note(self.note), (self.tmp / "App update problem.txt").read_text(encoding="utf-8")):
            self.assertIn(str(backup), text)
        self.assert_starts(self.tmp / "Auto Helper.app", ["open", "-n", str(self.tmp / "Auto Helper.app")],
                           [str(self.tmp / "Auto Helper.app")])
        backup = self.tmp / "Auto Helper.app.previous"   # not an app to a Mac's "open": it would only show the folder
        self.assert_starts(backup, [str(backup / "Contents" / "MacOS" / "Auto Helper")], [str(backup)])

    def assert_starts(self, app, on_a_mac, on_windows):
        for mac, command in ((True, on_a_mac), (False, on_windows)):
            with mock.patch.object(compat, "IS_MAC", mac), mock.patch.object(compat.subprocess, "Popen") as started:
                compat.launch_app(app)
            self.assertEqual(started.call_args.args[0], command)

    def test_nothing_is_swapped_while_the_old_app_is_still_open(self):
        """Catches: replacing files under an app that is still running (lost unsaved work)."""
        code, relaunch = self.run_helper(lambda app: None, closed=False)
        self.assertEqual(code, 1)
        self.assertEqual((self.target / "v.txt").read_text(), "old")
        relaunch.assert_not_called()
        self.assertIn("Nothing was changed", ri.take_note(self.note))


class Notes(TempFolderCase):
    def test_a_note_is_shown_once_and_a_helper_that_never_ran_says_nothing(self):
        """Catches: the same message at every start, or a message about an update that never
        happened."""
        note = self.tmp / "n.json"
        ri.write_note(note, status="ok", version="1.0.0", news=[])
        self.assertIn("Updated to version 1.0.0", ri.take_note(note))
        self.assertIsNone(ri.take_note(note))
        ri.write_note(note, status="pending", version="1.0.0", news=[])
        self.assertIsNone(ri.take_note(note))
        self.assertFalse(note.exists())
        note.write_text("{broken", encoding="utf-8")
        self.assertIsNone(ri.take_note(note))


class Staging(TempFolderCase):
    def test_a_single_file_download_is_staged_ready_to_run(self):
        """Catches: the Windows program being unpacked as if it were a zip, or left unrunnable."""
        download = self.tmp / "dl" / ru.WINDOWS_ASSET
        download.parent.mkdir()
        download.write_bytes(b"MZ fake")
        staged = ri.stage(download, self.tmp / "new")
        self.assertEqual(staged.read_bytes(), b"MZ fake")
        if os.name == "posix":
            self.assertTrue(staged.stat().st_mode & stat.S_IXUSR)

    def test_the_apps_own_check_decides_whether_a_staged_copy_is_good(self):
        """Catches: a copy that cannot start being installed because nobody ran it first."""
        if compat.IS_WIN:
            self.skipTest("uses a shell script as the stand-in program")
        app = self.tmp / "Fake.app"
        program = compat.app_executable(app) if compat.IS_MAC else app
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_text("#!/bin/sh\n[ \"$1\" = --self-test ] && exit 0\nexit 9\n")
        program.chmod(0o755)
        self.assertIsNone(ri.self_test(app))
        program.write_text("#!/bin/sh\necho broken >&2\nexit 4\n")
        self.assertIn("broken", ri.self_test(app))
        self.assertIn("didn't start", ri.self_test(self.tmp / "Missing.app"))

    @unittest.skipUnless(compat.IS_MAC, "a Mac app is a zip made by the Mac's own tool")
    def test_a_mac_app_survives_zip_and_unzip_with_links_and_run_permission(self):
        """Catches: an updated Mac app that no longer opens because unzipping lost the run
        permission or the links inside it."""
        app = self.tmp / "Zip Me.app"
        (app / "Contents" / "MacOS").mkdir(parents=True)
        program = app / "Contents" / "MacOS" / "Zip Me"
        program.write_text("#!/bin/sh\nexit 0\n")
        program.chmod(0o755)
        (app / "Contents" / "link").symlink_to("MacOS/Zip Me")
        archive = self.tmp / "dl" / "x.zip"
        archive.parent.mkdir()
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app), str(archive)], check=True)
        staged = ri.stage(archive, self.tmp / "new")
        self.assertTrue((staged / "Contents" / "link").is_symlink())
        self.assertTrue(os.access(staged / "Contents" / "MacOS" / "Zip Me", os.X_OK))
        self.assertIsNone(ri.self_test(staged))


class Guards(TempFolderCase):
    def test_a_download_run_from_its_translocated_copy_is_told_to_move_first(self):
        """Catches: an update that fails in a confusing way because the Mac runs a freshly
        downloaded app from a read-only copy."""
        fake = Path("/private/var/folders/xx/AppTranslocation/ABC/d/Autobattler Helper.app")
        with self.assertRaisesRegex(UpdateError, "into Applications"):
            ri.check_can_replace(fake)

    def test_a_folder_that_cannot_be_written_is_explained(self):
        """Catches: a swap failing halfway because the app sits where this user can't change it."""
        with mock.patch.object(ri.os, "access", return_value=False), \
                self.assertRaisesRegex(UpdateError, "can't change"):
            ri.check_can_replace(self.tmp / "App")


class WholeUpdate(TempFolderCase):
    def test_check_download_stage_and_hand_over_with_fake_release_data(self):
        """Catches: the pieces working alone but not together (the real order: ask GitHub,
        download, verify, unpack, test, then start the helper)."""
        import hashlib
        data = b"MZ new program"
        release = {"tag_name": "v99.0.0", "body": "- Fix a thing", "assets": [
            {"name": ru.WINDOWS_ASSET, "size": len(data), "browser_download_url": "https://github.com/a"},
            {"name": ru.WINDOWS_ASSET + ".sha256", "size": 70, "browser_download_url": "https://github.com/b"}]}
        target = self.tmp / "Apps" / "AutobattlerHelper.exe"
        target.parent.mkdir()
        target.write_bytes(b"old")
        note = self.tmp / "note.json"
        started = mock.Mock()
        import io
        with mock.patch.object(ru, "asset_name", return_value=ru.WINDOWS_ASSET), \
                mock.patch.object(ru, "record_check"), \
                mock.patch.object(ru.compat, "app_location", return_value=target), \
                mock.patch.object(ru, "state_path", return_value=note), \
                mock.patch.object(ru.release_install, "staging_folder", return_value=self.tmp / "stage"), \
                mock.patch.object(ru, "get_text", return_value=hashlib.sha256(data).hexdigest()), \
                mock.patch.object(ru, "_open", side_effect=lambda url: io.BytesIO(data)), \
                mock.patch.object(ri, "self_test", return_value=None), \
                mock.patch.object(ri.subprocess, "Popen", started):
            news = ru.check(fetch=lambda url: release)
            self.assertEqual(news, ["Version 99.0.0", "Fix a thing"])
            ru.apply()
        command = started.call_args.args[0]
        self.assertIn("--apply-update", command)
        self.assertEqual(command[command.index("--target") + 1], str(target))
        self.assertEqual(json.loads(note.read_text())["status"], "pending")
        self.assertEqual(target.read_bytes(), b"old")   # nothing replaced until the helper runs


if __name__ == "__main__":
    unittest.main()
