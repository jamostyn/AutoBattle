"""The packaged app's own parts: where card data lives, copying it onto a device, the start
flags, the self-test and the files a release must never carry. No window, no network."""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from autobattle import card_data_import as cdi
from autobattle import entry, paths, selftest
from autobattle.models import DataError
from autobattle.order_crew import CHECK_FLAG
from tests import helpers
from tests.helpers import PROJECT_ROOT, TempFolderCase, png

sys.path.insert(0, str(PROJECT_ROOT / "tools"))


def make_source(root):
    files = {"cards/cards.json": "{}", "cards/builds/1.json": "{}", "cards/classify_cards.py": "x",
             "effects/card_effects.json": "{}", "effects/status.json": "{}", "effects/one.py": "def run(ctx): pass",
             "effects/PROGRESS.md": "notes", "effects/tools/helper.py": "x", "card_art/card/A.png": "png",
             "tavern_rules.json": "{}", "library.json": "{}", "tests/test_x.py": "x", "demo_warbands.json": "{}"}
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        if name.endswith(".png"):
            (root / name).write_bytes(png(2, 2))   # a whole picture: damaged ones are not copied
        else:
            (root / name).write_text(text, encoding="utf-8")
    return root


class CardDataFolder(TempFolderCase):
    def test_the_environment_setting_wins_and_source_runs_use_the_project_data_folder(self):
        """Catches: the app reading card data from some other place than the one setting."""
        with mock.patch.dict(os.environ, {paths.CARD_DATA_ENV: str(self.tmp)}):
            self.assertEqual(paths.card_data_dir(), self.tmp)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(paths.CARD_DATA_ENV, None)
            with mock.patch.object(paths.compat, "IS_FROZEN", False):
                self.assertEqual(paths.card_data_dir(), paths.PROJECT_DATA)
            with mock.patch.object(paths.compat, "IS_FROZEN", True):
                self.assertEqual(paths.card_data_dir().name, "card_data")
                self.assertEqual(paths.card_data_dir().parent, paths.logs_dir().parent)

    def test_missing_card_data_is_named_in_plain_words_with_the_way_to_fix_it(self):
        """Catches: an installed app that silently shows nothing because the card data isn't there."""
        text = paths.missing_text(self.tmp)
        self.assertIn("the card file", text)
        self.assertIn("Import card data from a folder", text)
        make_source(self.tmp)
        self.assertIsNone(paths.missing_text(self.tmp))

    def test_update_notes_live_in_the_data_folder_not_in_the_card_data(self):
        """Catches: an update (or its leftovers) touching the card data."""
        with mock.patch.object(paths, "default_data_folder", return_value=self.tmp):
            path = paths.state_path("update_note.json")
        self.assertEqual(path, self.tmp / "app-state" / "update_note.json")


class ImportingCardData(TempFolderCase):
    def test_the_needed_parts_are_copied_and_the_rest_is_left_behind(self):
        """Catches: development scripts, notes or private tests landing on a device, or a needed
        part (effects, art, builds, rules) not arriving."""
        source, dest = make_source(self.tmp / "src"), self.tmp / "dest"
        summary = cdi.import_card_data(source, dest)
        got = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
        self.assertEqual(got, ["card_art/card/A.png", "cards/builds/1.json", "cards/cards.json",
                               "effects/card_effects.json", "effects/status.json", "tavern_rules.json"])
        self.assertEqual((summary.copied, summary.skipped), (6, 0))
        self.assertIsNone(paths.missing_text(dest))

    def test_repeating_copies_only_what_is_new_or_changed_and_deletes_nothing(self):
        """Catches: a second import re-copying 200 MB of pictures, ignoring a changed file, or
        deleting a card the device has and the source lacks."""
        source, dest = make_source(self.tmp / "src"), self.tmp / "dest"
        cdi.import_card_data(source, dest)
        (dest / "extra.json").write_text("mine", encoding="utf-8")
        (source / "card_art/card/B.png").write_bytes(png(3, 3))
        (source / "tavern_rules.json").write_text('{"changed": true}', encoding="utf-8")
        again = cdi.import_card_data(source, dest)
        self.assertEqual((again.copied, again.skipped), (2, 5))
        self.assertTrue((dest / "extra.json").exists())
        self.assertIn("changed", (dest / "tavern_rules.json").read_text(encoding="utf-8"))

    def test_a_damaged_picture_is_never_copied_and_is_counted(self):
        """Catches: pictures cut short when downloaded being copied onto a device (no window can
        draw them), or one replacing a good picture the device already has, silently."""
        source, dest = make_source(self.tmp / "src"), self.tmp / "dest"
        cdi.import_card_data(source, dest)
        good = (dest / "card_art/card/A.png").read_bytes()
        (source / "card_art/card/A.png").write_bytes(png(4, 4)[:30])
        (source / "card_art/card/C.png").write_bytes(png(4, 4)[:-12])
        again = cdi.import_card_data(source, dest)
        self.assertEqual(again.damaged, 2)
        self.assertEqual((dest / "card_art/card/A.png").read_bytes(), good)
        self.assertFalse((dest / "card_art/card/C.png").exists())
        self.assertIn("2 pictures in that folder are damaged", again.text())

    def test_the_users_own_library_is_never_touched_and_what_is_left_out_is_said(self):
        """Catches: an import replacing the user's own minions and warbands with the folder's, a
        program from the folder being put where the app runs it, or either left out in silence."""
        source, dest = make_source(self.tmp / "src"), self.tmp / "dest"
        dest.mkdir()
        mine = dest / "library.json"
        mine.write_text('{"mine": 1}', encoding="utf-8")
        for _ in range(2):
            text = cdi.import_card_data(source, dest).text()
            self.assertEqual(mine.read_text(encoding="utf-8"), '{"mine": 1}')
            self.assertIn("your own stay as they are", text)
            self.assertIn("1 effect script was not copied", text)
        self.assertEqual(list(dest.rglob("*.py")), [])
        (source / "library.json").unlink()
        (source / "effects/one.py").unlink()
        self.assertNotIn("not copied", cdi.import_card_data(source, dest).text())

    def test_the_project_folder_works_as_well_as_its_data_folder(self):
        """Catches: picking the folder that contains data/ being refused."""
        make_source(self.tmp / "project" / "data")
        self.assertEqual(cdi.find_source(self.tmp / "project"), self.tmp / "project" / "data")

    def test_a_wrong_folder_and_the_apps_own_folder_are_refused_plainly(self):
        """Catches: copying nothing and saying done, or copying a folder onto itself."""
        (self.tmp / "empty").mkdir()
        with self.assertRaisesRegex(DataError, "doesn't look like card data"):
            cdi.import_card_data(self.tmp / "empty", self.tmp / "dest")
        source = make_source(self.tmp / "src")
        with self.assertRaisesRegex(DataError, "already uses"):
            cdi.import_card_data(source, source)

    def test_the_command_line_copy_reports_and_fails_on_a_wrong_folder(self):
        """Catches: the headless copy printing nothing or exiting 0 on a mistake."""
        make_source(self.tmp / "src")
        with mock.patch.object(paths, "CARD_DATA_DIR", self.tmp / "dest"), \
                mock.patch.object(cdi.paths, "CARD_DATA_DIR", self.tmp / "dest"), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(cdi.main([str(self.tmp / "src")]), 0)
            self.assertIn("Copied 6 files", printed.call_args_list[0].args[0])
            self.assertEqual(cdi.main([str(self.tmp)]), 1)


class StartFlags(unittest.TestCase):
    def test_each_flag_starts_its_own_part(self):
        """Catches: the packaged app opening a window when the build, the updater or the
        card-data copy asked for something else."""
        with mock.patch("autobattle.selftest.run", return_value=0) as test:
            self.assertEqual(entry.run(["--self-test", "out.txt"]), 0)
            test.assert_called_once_with(["out.txt"])
        with mock.patch("autobattle.release_install.helper_main", return_value=0) as helper:
            entry.run(["--apply-update", "--target", "t"])
            helper.assert_called_once_with(["--target", "t"])
        with mock.patch("autobattle.card_data_import.main", return_value=0) as copy:
            entry.run(["--import-card-data", "folder"])
            copy.assert_called_once_with(["folder"])
        with mock.patch("autobattle.gui.app.main", return_value=0) as window:
            entry.run([])
            window.assert_called_once_with()


class OneCopy(TempFolderCase):
    def test_a_second_copy_on_the_same_library_does_not_open(self):
        """Catches: two open windows saving over each other; a copy that crashed, or another library, blocking the app."""
        from autobattle.gui import app
        library, other = self.tmp / "library.json", self.tmp / "other.json"
        code = ("import sys; from pathlib import Path; from unittest import mock; from autobattle.gui import app\n"
                "with mock.patch.object(app.paths, 'state_path', lambda name: Path(sys.argv[1]) / name):\n"
                "    with app.only_copy(sys.argv[2], 0) as alone:\n"
                "        print(alone, flush=True); sys.stdin.read()")
        command = lambda path: [sys.executable, "-c", code, str(self.tmp), str(path)]
        with mock.patch.object(app.paths, "state_path", lambda name: self.tmp / name):
            with subprocess.Popen(command(library), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  cwd=PROJECT_ROOT) as first:
                self.assertEqual(first.stdout.readline().strip(), "True")
                with app.only_copy(library, 0) as alone:
                    self.assertFalse(alone)
                with app.only_copy(other, 0) as alone:
                    self.assertTrue(alone)
                first.kill()
                first.communicate()
            with app.only_copy(library, 5) as alone:
                self.assertTrue(alone)
        with mock.patch.object(app.paths, "state_path", lambda name: self.tmp / "no such folder" / name), \
                app.only_copy(library, 0) as alone:   # nowhere to put the lock: the app still opens
            self.assertTrue(alone)


class SelfTest(TempFolderCase):
    def test_a_whole_program_passes_and_a_broken_part_is_named(self):
        """Catches: a build missing its icons or example effects passing its own check, or a
        failing check exiting 0 so a bad update is installed."""
        self.assertEqual(selftest.checks(), [])
        report = self.tmp / "report.txt"
        self.assertEqual(selftest.run([str(report)]), 0)
        self.assertIn("self-test OK", report.read_text(encoding="utf-8"))
        with mock.patch.object(selftest, "resource_path", return_value=self.tmp):
            problems = selftest.checks()
        self.assertTrue(any(p.startswith("bundled files") for p in problems))
        empty = mock.Mock(**{"cert_store_stats.return_value": {"x509_ca": 0}})   # a Mac app with no certificates
        with mock.patch.object(selftest, "IS_MAC", True), mock.patch.object(selftest, "tls_context", return_value=empty):
            self.assertTrue(any(p.startswith("secure connections") for p in selftest.checks()))
        with mock.patch.object(selftest, "checks", return_value=["x: broke"]):
            self.assertEqual(selftest.run([str(report)]), 1)
            self.assertIn("FAILED", report.read_text(encoding="utf-8"))


class BuildFilesAgree(TempFolderCase):
    def test_both_builds_bundle_the_icons_and_example_effects_and_run_the_self_test(self):
        """Catches: a build that leaves out a bundled folder or the shared code (the built app then fails its own
        check only on the user's computer), or skips the self-test."""
        for name in ("build_mac.sh", "build_exe.ps1"):
            text = (PROJECT_ROOT / name).read_text(encoding="utf-8")
            for needle in ("example_effects", "assets", "--self-test", CHECK_FLAG, "run.py",
                           "--collect-submodules workspace_shared"):   # shared parts are loaded by name
                self.assertIn(needle, text, f"{name} lacks {needle}")
        workflow = (PROJECT_ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertIn("autobattle.__version__", workflow)
        self.assertEqual(workflow.count(CHECK_FLAG), 2)   # the built Mac app and the built Windows app

    def test_a_build_stops_when_a_licence_text_is_missing(self):
        """Catches: an app released without its licence or a bundled part's notice (a text gone from the project,
        the building Python or a build package, or a library nobody listed), or a build that skips the check."""
        import licence_texts as lt
        for name, step in (("build_mac.sh", "licence_texts.py"), ("build_exe.ps1", "licence_texts.py")):
            text = (PROJECT_ROOT / name).read_text(encoding="utf-8")
            self.assertLess(text.index(f"{step} collect"), text.index("-m PyInstaller"), name)
            self.assertLess(text.index("-m PyInstaller"), text.index(f"{step} check"), name)
            self.assertIn("build/licences", text)
        root = self.tmp / "project"
        shutil.copytree(PROJECT_ROOT / "licenses", root / "licenses")
        for file in ("LICENSE", "THIRD_PARTY_NOTICES.md", "requirements-build.txt"):
            shutil.copyfile(PROJECT_ROOT / file, root / file)
        python, tool_text, dest = self.tmp / "python", self.tmp / "tool" / "COPYING.txt", self.tmp / "texts"
        for path in (python / "LICENSE.txt", tool_text):   # a made-up building Python and build packages
            path.parent.mkdir()
            path.write_text("made up", encoding="utf-8")
        package = mock.Mock(version="1", files=[mock.Mock(parts=("x-1.dist-info", "COPYING.txt"))],
                            **{"locate_file.return_value": tool_text})

        def collect(windows=False):
            lt.collect(dest, root, [python], lambda name: package, windows)

        collect()
        for file in ("LICENSE", "THIRD_PARTY_NOTICES.md", "openssl.txt", "Python/LICENSE.txt",
                     "pyinstaller-1/COPYING.txt"):
            self.assertTrue((dest / file).is_file(), file)
        with self.assertRaisesRegex(SystemExit, "Microsoft"):
            collect(windows=True)
        (root / "THIRD_PARTY_NOTICES.md").unlink()
        (root / "licenses" / "openssl.txt").unlink()
        package.files = []
        with self.assertRaises(SystemExit) as stopped:
            collect()
        for missing in ("THIRD_PARTY_NOTICES.md", "licenses/openssl.txt", "package pyinstaller"):
            self.assertIn(missing, str(stopped.exception))
        toc = self.tmp / "Analysis-00.toc"

        def check(*binaries, owners={}):
            entries = [("json", "j.py", "PYMODULE")] + [(name, name, "BINARY") for name in binaries]
            toc.write_text(repr((["run.py"], entries)), encoding="utf-8")
            lt.check(toc, dest, owners)

        (dest / "tcltk.txt").write_text("x", encoding="utf-8")
        (dest / "libtommath.txt").write_text("x", encoding="utf-8")
        check("libtcl8.6.dylib", "libtommath.dylib", "tk86t.dll", "VCRUNTIME140.dll", "lib-dynload/_ssl.cpython-312-darwin.so")
        for binaries, owners, said in ((("libnew.1.dylib",), {}, "libnew"), (("libssl-3.dll",), {}, "openssl.txt"),
                                       ((), {"json": ["somepackage"]}, "somepackage")):
            (dest / "openssl.txt").unlink(missing_ok=True)
            with self.assertRaisesRegex(SystemExit, said):
                check(*binaries, owners=owners)

    def test_only_one_job_creates_the_draft_release(self):
        """Catches: build jobs that each create a release (drafts do not lock a tag, so two
        drafts appeared, one empty), or a build that does not wait for the draft job."""
        workflow = (PROJECT_ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertEqual(workflow.count("gh release create"), 1)
        draft_job, build_job = workflow.split("\n  build:\n")
        self.assertIn("gh release create", draft_job)
        self.assertIn("needs: draft", build_job)
        self.assertNotIn("gh release create", build_job)
        self.assertIn("--clobber", build_job)

    @unittest.skipUnless(shutil.which("bash") and shutil.which("git"), "needs bash and git")
    @unittest.skipIf(os.name == "nt", "release.yml runs this comparison only in the `tested` job on ubuntu-latest, never on Windows")
    def test_a_release_skips_testing_only_for_files_dev_tests_passed_apart_from_version_and_changelog(self):
        """Catches: the skip never matching (the release writes its own version into autobattle/__init__.py and adds
        its CHANGELOG.md section, so a plain tree hash always differed), or matching when any other file differs.
        Runs the workflow's own comparison on made-up commits."""
        import re
        workflow = (PROJECT_ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        function = re.search(r"^ +(norm\(\) \{.*?^ +\})$", workflow, re.M | re.S).group(1)
        with helpers.temp_folder() as folder:
            def git(*args, **options):
                if "input" in options:   # bytes: text mode would turn each newline into CRLF on Windows
                    options["input"] = options["input"].encode()
                return subprocess.run(["git", "--git-dir", folder, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                                      check=True, capture_output=True, **options).stdout.decode().strip()

            def commit(version, other, changelog="old"):   # a bare repository: the commit is built from blobs and trees
                def blob(text):
                    return git("hash-object", "-w", "--stdin", input=text)
                package = git("mktree", input=f"100644 blob {blob(f'__version__ = ' + chr(34) + version + chr(34) + chr(10))}\t__init__.py\n")
                top = git("mktree", input=f"100644 blob {blob(changelog)}\tCHANGELOG.md\n100644 blob {blob(other)}\tother.py\n"
                                          f"040000 tree {package}\tautobattle\n")
                return git("commit-tree", top, "-m", "c")
            git("init", "-q", "--bare", "--template=")
            tested, released = commit("0.1.15", "a"), commit("0.1.16", "a", changelog="old and a new section")
            changed = commit("0.1.16", "b", changelog="old and a new section")
            def norm(commit_id):
                script = function + f'\nnorm {commit_id}'
                done = subprocess.run(["bash", "-c", script], env={**os.environ, "GIT_DIR": folder}, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                return done.stdout
            self.assertEqual(norm(tested), norm(released))
            self.assertNotEqual(norm(released), norm(changed))

    def test_only_the_release_runs_the_full_python_matrix(self):
        """Catches: dev-tests runs 6 jobs per push again, or the release stops passing all three Pythons."""
        tests = (PROJECT_ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        release = (PROJECT_ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertIn("""inputs.pythons || '["3.12"]'""", tests)   # the Python the app is built with
        self.assertIn("branches: [dev-tests, dev-probe]", tests)
        self.assertIn(".probe-tests", tests)
        self.assertNotIn("'3.10'", tests)
        self.assertIn("""pythons: '["3.10", "3.12", "3.x"]'""", release)

    def test_the_release_publishes_itself_only_after_everything_is_attached(self):
        """Catches: a publish that runs after a failed build, does not check the files, or breaks on a re-run."""
        workflow = (PROJECT_ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        publish = workflow.split("\n  publish:\n")[1]
        self.assertIn("needs: [draft, build, tested, matrix]", publish)
        self.assertNotIn("always()", publish)
        # runs after a skipped matrix (dev-tests had passed these files) but never after a failed build or matrix
        for part in ("needs.draft.result == 'success'", "needs.build.result == 'success'",
                     "needs.matrix.result == 'success' || needs.matrix.result == 'skipped'"):
            self.assertIn(part, publish)
        self.assertIn("gh release edit", publish)
        self.assertIn("--draft=false --latest", publish)
        for name in ("AutobattlerHelper-mac-arm64.zip", "AutobattlerHelper-mac-arm64.zip.sha256",
                     "AutobattlerHelper-windows-x64.exe", "AutobattlerHelper-windows-x64.exe.sha256"):
            self.assertIn(name, publish)
        self.assertLess(publish.index("already published"), publish.index("gh release edit"))
        self.assertEqual(workflow.count("--draft=false"), 1)
        self.assertEqual(workflow.count("\npermissions:\n  contents: write"), 1)   # nothing wider

    def test_the_icon_files_exist_and_are_the_ones_the_program_draws(self):
        """Catches: a stale icon file after the drawing changed."""
        from autobattle.gui.app_identity import icon_png
        self.assertEqual((PROJECT_ROOT / "assets" / "app.png").read_bytes()[:8], icon_png(16)[:8])
        for name in ("app.ico", "app.icns"):
            self.assertTrue((PROJECT_ROOT / "assets" / name).stat().st_size > 1000)


if __name__ == "__main__":
    unittest.main()
