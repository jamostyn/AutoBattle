"""Finding, downloading and checking a newer release, with made-up release data and local files."""

import hashlib
import io
import re
import unittest
from pathlib import Path
from unittest import mock

from autobattle import release_update as ru
from autobattle import daily, web
from autobattle.updates import UpdateError
from tests.helpers import PROJECT_ROOT, TempFolderCase


def fake_release(tag="v0.2.0", body="- Fix a thing\n- Add a thing", data=b"program bytes",
                 names=(ru.MAC_ASSET, ru.WINDOWS_ASSET)):
    assets = []
    for name in names:
        assets.append({"name": name, "size": len(data),
                       "browser_download_url": f"https://github.com/x/y/releases/download/{tag}/{name}"})
        assets.append({"name": name + ru.CHECKSUM_SUFFIX, "size": 70,
                       "browser_download_url": f"https://github.com/x/y/releases/download/{tag}/{name}.sha256"})
    return {"tag_name": tag, "body": body, "assets": assets}


class Versions(unittest.TestCase):
    def test_versions_compare_as_numbers_not_text(self):
        """Catches: 0.10.0 looking older than 0.9.0 (text order), an equal version offered
        again, or a beta tag being taken for a release."""
        self.assertTrue(ru.is_newer("0.10.0", "0.9.0"))
        self.assertTrue(ru.is_newer("v1.0.0", "0.99.99"))
        self.assertFalse(ru.is_newer("0.2.0", "0.2.0"))
        self.assertFalse(ru.is_newer("0.1.9", "0.2.0"))
        with self.assertRaises(ValueError):
            ru.parse_version("v1.0.0-beta")

    def test_each_system_gets_its_own_file_and_unsupported_ones_say_so(self):
        """Catches: a Mac downloading the Windows program, or an Intel Mac being offered a
        build that can't run on it."""
        self.assertEqual(ru.asset_name(is_mac=True, is_win=False, machine="arm64"), ru.MAC_ASSET)
        self.assertEqual(ru.asset_name(is_mac=False, is_win=True, machine="AMD64"), ru.WINDOWS_ASSET)
        with self.assertRaisesRegex(UpdateError, "Apple chip"):
            ru.asset_name(is_mac=True, is_win=False, machine="x86_64")
        with self.assertRaises(UpdateError):
            ru.asset_name(is_mac=False, is_win=False)


class ReadingGitHub(unittest.TestCase):
    def test_release_data_becomes_what_the_app_needs(self):
        """Catches: the wrong file or checksum being picked, or release notes showing as raw
        markdown."""
        release = ru.release_from_api(fake_release(), ru.WINDOWS_ASSET)
        self.assertEqual(release.version, "0.2.0")
        self.assertEqual(release.news, ["Fix a thing", "Add a thing"])
        self.assertTrue(release.asset_url.endswith(ru.WINDOWS_ASSET))
        self.assertTrue(release.checksum_url.endswith(ru.WINDOWS_ASSET + ".sha256"))

    def test_a_release_missing_this_systems_file_is_refused_in_plain_words(self):
        """Catches: a crash (KeyError) when a release was published without every file."""
        with self.assertRaisesRegex(UpdateError, "missing a file"):
            ru.release_from_api(fake_release(names=(ru.MAC_ASSET,)), ru.WINDOWS_ASSET)
        with self.assertRaisesRegex(UpdateError, "missing a file"):
            ru.release_from_api({"tag_name": "nightly", "assets": []}, ru.MAC_ASSET)

    def test_no_release_yet_and_already_newest_both_mean_no_update(self):
        """Catches: an error shown to the user before anything was ever published, or the
        newest version being offered to itself."""
        self.assertIsNone(ru.newer_release("0.1.0", ru.MAC_ASSET, fetch=lambda url: None))
        self.assertIsNone(ru.newer_release("0.2.0", ru.MAC_ASSET, fetch=lambda url: fake_release()))
        found = ru.newer_release("0.1.0", ru.MAC_ASSET, fetch=lambda url: fake_release())
        self.assertEqual(found.version, "0.2.0")

    def test_a_wrong_address_is_refused_before_anything_is_sent(self):
        """Catches: the updater not using the address check, or answering with a traceback."""
        with mock.patch.object(web.urllib.request, "build_opener") as opener, \
                self.assertRaisesRegex(UpdateError, "isn't GitHub"):
            ru._open("https://evilgithub.com/x")
        opener.assert_not_called()

    def test_no_network_is_a_plain_message(self):
        """Catches: a crash with a traceback when the computer is offline."""
        with mock.patch.object(web.urllib.request.OpenerDirector, "open", side_effect=OSError("offline")):
            with self.assertRaisesRegex(UpdateError, "internet connection"):
                ru.get_json(ru.API_LATEST)


class Downloading(TempFolderCase):
    DATA = b"pretend program" * 1000

    def release(self, data=None):
        return ru.release_from_api(fake_release(data=self.DATA if data is None else data),
                                   ru.WINDOWS_ASSET)

    def run_download(self, served: bytes, published_sha: str):
        reply = lambda url: io.BytesIO(served)          # noqa: E731
        return ru.download(self.release(), self.tmp / "dl", get=lambda url: published_sha + "  file\n",
                           opener=reply)

    def test_a_good_download_is_kept(self):
        """Catches: a correct file being rejected."""
        path = self.run_download(self.DATA, hashlib.sha256(self.DATA).hexdigest())
        self.assertEqual(path.read_bytes(), self.DATA)

    def test_a_changed_or_cut_short_download_is_thrown_away(self):
        """Catches: a corrupted or tampered file (same size, different content, or shorter or
        longer) being installed."""
        good = hashlib.sha256(self.DATA).hexdigest()
        for served in (b"X" * len(self.DATA), self.DATA[:-5], self.DATA + b"extra"):
            with self.subTest(size=len(served)), self.assertRaisesRegex(UpdateError, "checksum"):
                self.run_download(served, good)
            self.assertFalse((self.tmp / "dl" / ru.WINDOWS_ASSET).exists())

    def test_an_unreadable_checksum_refuses_the_update(self):
        """Catches: installing with no usable published checksum."""
        with self.assertRaisesRegex(UpdateError, "unreadable"):
            self.run_download(self.DATA, "not-a-hash")


class OncePerDay(TempFolderCase):
    def test_the_automatic_check_runs_at_most_once_a_day(self):
        """Catches: a check at every start-up (rate limit use), or never checking again."""
        stamp = self.tmp / "stamp.json"
        self.assertTrue(ru.check_is_due(1000, stamp))
        ru.record_check(1000, stamp)
        self.assertFalse(ru.check_is_due(1000 + daily.EVERY_S - 1, stamp))
        self.assertTrue(ru.check_is_due(1000 + daily.EVERY_S, stamp))
        stamp.write_text("garbage", encoding="utf-8")
        self.assertTrue(ru.check_is_due(5000, stamp))

    def test_checking_records_the_time_only_when_github_answered(self):
        """Catches: an offline start-up using up the day's check."""
        with mock.patch.object(ru, "record_check") as record, \
                mock.patch.object(ru, "asset_name", return_value=ru.MAC_ASSET):
            with self.assertRaises(UpdateError):
                ru.check(fetch=mock.Mock(side_effect=UpdateError("offline")))
            record.assert_not_called()
            self.assertEqual(ru.check(fetch=lambda url: None), [])
            record.assert_called_once_with()


class NamesAgree(unittest.TestCase):
    def test_file_names_match_in_the_app_the_build_scripts_and_the_workflow(self):
        """Catches: renaming a release file in one place so the app can't find what the build
        made, or the workflow publishes (an update that never arrives)."""
        read = lambda name: (PROJECT_ROOT / name).read_text(encoding="utf-8")   # noqa: E731
        self.assertIn(ru.MAC_ASSET, read("build_mac.sh"))
        self.assertIn(ru.WINDOWS_ASSET, read("build_exe.ps1"))
        workflow = read(".github/workflows/release.yml")
        for name in (ru.MAC_ASSET, ru.WINDOWS_ASSET):
            self.assertIn(name, workflow)
        self.assertIn(ru.REPO, read("README.md"))
        self.assertIsNotNone(re.fullmatch(r"[\w.-]+/[\w.-]+", ru.REPO))


if __name__ == "__main__":
    unittest.main()
