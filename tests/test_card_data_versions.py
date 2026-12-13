"""Published card data: the signature, the contents list, putting a version in place and which one is used.
Made-up cards, throwaway keys, temp folders. Nothing here touches a real card-data folder."""

import gzip
import hashlib
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from autobattle import card_data_check, card_data_contents, card_data_files, card_data_versions, compat, paths
from autobattle.card_data_contents import NeedsNewerApp, Refused, read_contents
from autobattle.card_data_versions import Versions, unpack
from autobattle.models import DataError
from autobattle.signature import is_signed
from tests.helpers import PROJECT_ROOT, TempFolderCase
from tests.throwaway_keys import make_key, sign

KEYS = (make_key(1)[0],)
APP = "0.5.0"


def cards(name="Made Up Cat"):
    return [{"id": "FAKE_1", "dbfId": 1, "name": name, "type": "MINION", "set": "BATTLEGROUNDS", "techLevel": 1,
             "attack": 2, "health": 3, "isBattlegroundsPoolMinion": True, "races": ["BEAST"]},
            {"id": "FAKE_2", "dbfId": 2, "name": "Made Up Ring", "type": "HERO_POWER", "set": "BATTLEGROUNDS"}]


def full_files(**changed):
    """published name -> contents, unpacked"""
    tiers = {str(t): 1 for t in range(1, 7)}
    files = {"cards.json.gz": cards(), "tavern_rules.json": {"copies": tiers, "shop_size": tiers},
             "card_effects.json": {"cards": {"FAKE_1": [{"trigger": "deathrattle", "action": "summon",
                                                         "minion_card": "FAKE_1", "count": 1}]}},
             "status.json": {"FAKE_1": "approx"}, "golden_to_normal.json": {"FAKE_1G": "FAKE_1"}}
    files.update(changed)
    return {name: data if isinstance(data, bytes) else json.dumps(data).encode() for name, data in files.items()}


def publish(version=1, key=1, edit=None, label=None, **changed):
    """(signed contents list, published name -> bytes). ``edit(list)`` changes the list before it is signed."""
    full = full_files(**changed)
    sent = {name: gzip.compress(data, mtime=0) if name.endswith(".gz") else data for name, data in full.items()}
    listed = {"schema": 1, "version": version, "date": "2026-01-02", "game_build": 1, "needs_app": "0.4.0",
              "news": ["Made-up change"],
              "files": {n: {"size": len(sent[n]), "sha256": hashlib.sha256(sent[n]).hexdigest(), "blob": "a" * 40,
                            "full_size": len(full[n]), "full_sha256": hashlib.sha256(full[n]).hexdigest()}
                        for n in sent}}
    if edit:
        edit(listed)
    body = listed if isinstance(listed, bytes) else json.dumps(listed).encode()
    signature = sign(body, key) if label is None else sign(body, key, label=label)
    return signature.hex().encode() + b"\n" + body, sent


class Signatures(unittest.TestCase):
    def test_only_the_right_key_on_the_exact_data_counts(self):
        """Catches: a changed list, another person's key, a signature made for something else or no key at all passing."""
        good = sign(b"data", 1)
        self.assertTrue(is_signed(b"data", good, KEYS))
        self.assertTrue(is_signed(b"data", good, (make_key(2)[0], *KEYS)))   # any one of the app's keys
        for data, signature, keys in ((b"datA", good, KEYS), (b"data", sign(b"data", 2), KEYS), (b"data", good, ()),
                                      (b"data", sign(b"data", 1, label=b""), KEYS),
                                      (b"data", good[:-1], KEYS), (b"data", b"\0" + good, KEYS), (b"data", b"", KEYS),
                                      (b"data", b"\0" * 384, KEYS), (b"data", b"\0" * 383 + b"\1", KEYS),
                                      (b"data", b"\xff" * 384, KEYS), (b"data", good, (KEYS[0] >> 8,))):
            self.assertFalse(is_signed(data, signature, keys))
        self.assertFalse(is_signed(b"data", (int.from_bytes(good, "big") + KEYS[0]).to_bytes(385, "big")[-384:], KEYS))

    def test_the_padding_must_be_exact(self):
        """Catches: the classic forgery, a block with short padding and spare bytes after the digest."""
        tail = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(
            b"Autobattler Helper card data, format 1\n" + b"data").digest()
        fill = 384 - 3 - len(tail)
        for block in (b"\0\1" + b"\xff" * 8 + b"\0" + tail + b"\0" * (fill - 8), b"\0\2" + b"\xff" * fill + b"\0" + tail,
                      b"\0\1" + b"\xff" * (fill - 1) + b"\xfe\0" + tail, b"\0\1" + b"\xff" * (fill + 19) + b"\0" + tail[19:]):
            self.assertEqual(len(block), 384)
            self.assertFalse(is_signed(b"data", sign(b"data", 1, block=block), KEYS))

    def test_without_a_real_key_nothing_is_accepted(self):
        """Catches: a test key left in the app, or an empty key list meaning 'no check'."""
        from autobattle import signature
        self.assertNotIn(KEYS[0], signature.PUBLIC_KEYS)
        self.assertNotIn(make_key(2)[0], signature.PUBLIC_KEYS)
        with self.assertRaises(Refused):
            read_contents(publish()[0], app=APP)


class ContentsList(unittest.TestCase):
    def read(self, signed, app=APP):
        return read_contents(signed, KEYS, app)

    def test_a_good_list_is_read(self):
        contents = self.read(publish(7)[0])
        self.assertEqual((contents.version, contents.news, set(contents.files)),
                         (7, ("Made-up change",), set(card_data_files.BY_NAME)))

    def test_anything_odd_is_refused_even_when_signed(self):
        """Catches: a name that leaves the folder, a program, an extra or missing file, a version that is not a
        plain number, or a size past the limit getting through, or a crash instead of a plain refusal."""
        def files(change):
            return lambda raw: change(raw["files"])
        entry = {"size": 1, "sha256": "a" * 64, "blob": "a" * 40, "full_size": 1, "full_sha256": "a" * 64}
        bad = [files(lambda f, n=name: f.update({n: entry})) for name in
               ("../library.json", "/etc/hosts", "effects\\x.py", "evil.py", "cards.json", "library.json")]
        bad += [files(lambda f: f.pop("status.json")), files(lambda f: f["status.json"].pop("sha256")),
                files(lambda f: f["status.json"].update(full_size=2)), lambda raw: raw.update(files=[]),
                files(lambda f: f["cards.json.gz"].update(full_size=10 ** 12))]
        bad += [lambda raw, v=value: raw.update(version=v) for value in (0, -1, True, 1.5, "1", "../1", None, 10 ** 30)]
        bad += [lambda raw: raw.pop("schema"), lambda raw: raw.update(needs_app="soon"), lambda raw: raw.update(needs_app=4),
                lambda raw: raw.update(news="x"), lambda raw: raw.update(date="yesterday"),
                lambda raw: raw.update(news=["x" * 1000])]
        for number, edit in enumerate(bad):
            with self.subTest(number=number), self.assertRaises(Refused) as caught:
                self.read(publish(edit=edit)[0])
            self.assertNotIsInstance(caught.exception, NeedsNewerApp)

    def test_signed_bytes_that_are_not_a_list_are_refused(self):
        """Catches: a traceback, or two readings of a name given twice."""
        for body in (b"", b"[]", b"null", b"{", b"\xff\xfe", b"[" * 100000,
                     b'{"schema": 1, "schema": 2, "needs_app": "0.1.0"}'):
            with self.subTest(body=body[:20]), self.assertRaises(Refused):
                self.read(sign(body, 1).hex().encode() + b"\n" + body)

    def test_the_signature_comes_first(self):
        """Catches: believing anything in an unsigned or changed list, even that a newer app is needed."""
        signed, _ = publish(edit=lambda raw: raw.update(needs_app="9.0.0"), key=2)
        good = publish()[0]
        for data in (signed, good + b" ", good.replace(b"0.4.0", b"9.4.0"), good.partition(b"\n")[2], b"", b"\n",
                     good.upper(), b" " + good, good[:900], good + b" " * 10 ** 6):
            with self.assertRaisesRegex(Refused, "isn't signed"):
                self.read(data)

    def test_data_for_a_newer_app_says_so(self):
        """Catches: 'damaged' being shown, and the person left without knowing that updating the app helps."""
        for edit in (lambda raw: raw.update(needs_app="0.10.0"),
                     lambda raw: (raw.update(schema=2), raw["files"].update(new={}))):
            with self.assertRaises(NeedsNewerApp):
                self.read(publish(edit=edit)[0])
        self.read(publish(edit=lambda raw: raw.update(needs_app=APP))[0])


class Unpacking(unittest.TestCase):
    def test_a_packed_file_never_grows_past_its_limit(self):
        """Catches: a small file filling the memory or disk, or damaged and trailing bytes being accepted."""
        self.assertEqual(unpack(gzip.compress(b"x" * 100), 100), b"x" * 100)
        bomb = gzip.compress(b"\0" * 10_000_000)
        with mock.patch.object(card_data_versions.zlib, "decompressobj", wraps=card_data_versions.zlib.decompressobj):
            for data in (bomb, gzip.compress(b"x" * 101), b"not packed", gzip.compress(b"x")[:-4],
                         gzip.compress(b"x") + b"more", gzip.compress(b"x") * 2, b""):
                with self.assertRaises(Refused):
                    unpack(data, 100)


class Installing(TempFolderCase):
    def setUp(self):
        super().setUp()
        self.store = Versions(self.tmp / "versions", KEYS, APP)

    def install(self, version, problems=lambda folder: [], store=None, **changed):
        return (store or self.store).install(*publish(version, **changed), problems)

    def used(self):
        found = self.store.in_use()
        return found and found[0]

    def test_the_newest_is_used_the_one_before_is_kept_and_older_ones_go_once_it_loaded(self):
        """Catches: no way back, versions piling up (10 MB each), or the old one deleted before the new one worked."""
        self.assertIsNone(self.store.in_use())
        for version in (1, 2, 5):
            self.install(version)
        self.assertEqual(self.used(), 5)
        self.assertTrue(self.store.path(1).exists())
        self.store.loaded(5, worked=True)
        self.assertEqual(self.store._numbers(), [5, 2])
        where = self.store.in_use()[1]
        self.assertEqual(json.loads((where / "cards/cards.json").read_text())[0]["name"], "Made Up Cat")

    def test_an_older_or_the_same_version_is_refused(self):
        """Catches: someone offering old, rightly signed data again (also after the newer one was given up)."""
        self.install(3)
        self.install(4)
        self.store.loaded(4, worked=False)
        self.assertEqual(self.used(), 3)
        for version in (1, 3, 4):
            with self.subTest(version=version), self.assertRaises(Refused):
                self.install(version)
            self.assertFalse(self.store.wanted(read_contents(publish(version)[0], KEYS, APP)))
        with self.assertRaises(Refused):   # nor by a newer app, which forgets what the old one gave up
            self.install(4, store=Versions(self.store.folder, KEYS, "0.6.0"))
        self.install(5)
        self.assertEqual(self.used(), 5)

    def test_wrong_files_change_nothing(self):
        """Catches: a file that was swapped, cut short, left out or added being stored."""
        self.install(1)
        before = sorted(p.name for p in self.store.folder.iterdir())
        signed, files = publish(2)
        for change in ({"status.json": b"{}"}, {"cards.json.gz": files["cards.json.gz"][:-1]}, {"evil.py": b"x"},
                       {"cards.json.gz": gzip.compress(b"other", mtime=0)}):
            with self.subTest(change=list(change)), self.assertRaises(Refused):
                self.store.install(signed, {**files, **change}, lambda folder: [])
        with self.assertRaises(Refused):
            self.store.install(signed, {n: d for n, d in files.items() if n != "status.json"}, lambda folder: [])
        self.assertEqual(sorted(p.name for p in self.store.folder.iterdir()), before)
        self.assertEqual(self.used(), 1)

    def test_data_that_does_not_load_is_refused_and_not_tried_again_by_this_app(self):
        """Catches: switching to data the app can't read, or fetching the same bad version every day for ever."""
        self.install(1)
        with self.assertRaisesRegex(Refused, "odd effect"):
            self.install(2, problems=lambda folder: ["odd effect"])
        self.assertEqual(self.used(), 1)
        contents = read_contents(publish(2)[0], KEYS, APP)
        self.assertFalse(self.store.wanted(contents))
        newer = Versions(self.store.folder, KEYS, "0.6.0")
        self.assertTrue(newer.wanted(contents))
        self.install(2, store=newer)
        self.assertEqual(newer.in_use()[0], 2)

    def test_stopped_at_any_step_the_old_version_stays_in_use_and_trying_again_works(self):
        """Catches: a crash, a full disk or a quit half way leaving mixed or half-written card data in use."""
        self.install(1)
        steps = [(card_data_versions, "_write_down"), (card_data_versions.os, "replace"),
                 (card_data_versions.os, "fsync"), (card_data_versions.tempfile, "mkdtemp"),
                 (card_data_versions.tempfile, "mkstemp")]
        version = 2
        for owner, name in steps:
            real = getattr(owner, name)
            for allowed in range(12):
                calls = []

                def stop(*args, **kwargs):
                    calls.append(1)
                    if len(calls) > allowed:
                        raise OSError("disk full")
                    return real(*args, **kwargs)
                with self.subTest(step=name, allowed=allowed), mock.patch.object(owner, name, stop):
                    try:
                        self.install(version)
                    except DataError as problem:
                        self.assertIn("stays", str(problem))
                        self.assertEqual(self.used(), version - 1)
                        continue
                self.assertEqual(self.used(), version)   # enough steps were allowed: it went through
                version += 1
                break
            else:
                self.fail(f"{name} never got through")

    def test_a_version_damaged_on_disk_falls_back_to_the_one_before(self):
        """Catches: a half-changed version being used because it was good once."""
        for spoil in (lambda f: (f / "tavern_rules.json").write_text("{}"), lambda f: (f / "effects/status.json").unlink(),
                      lambda f: (f / "contents.signed").write_bytes(publish(1)[0])):
            store = self.store = Versions(self.tmp / str(id(spoil)), KEYS, APP)
            self.install(1)
            self.install(2)
            spoil(store.path(2))
            self.assertEqual(self.used(), 1)
            spoil(store.path(1))
            (store.path(1) / "contents.signed").write_bytes(b"")
            self.assertIsNone(self.store.in_use())

    def test_the_damaged_version_in_use_can_be_fetched_again_but_no_older_one(self):
        """Catches: a file cut short by a power cut leaving the app on old card data until the next version."""
        self.install(1)
        self.install(2)
        (self.store.path(2) / "cards/cards.json").write_bytes(b"[")
        self.assertEqual(self.used(), 1)
        self.assertTrue(self.store.wanted(read_contents(publish(2)[0], KEYS, APP)))
        with self.assertRaises(Refused):
            self.install(1)
        self.install(2)
        self.assertEqual((self.used(), self.store.state()["previous"]), (2, 1))

    def test_two_bad_versions_in_a_row_lead_back_to_the_one_that_worked(self):
        """Catches: two updates installed without a restart, both failing, and then no card data at all."""
        for version in (1, 2, 3):
            self.install(version)
        self.store.loaded(3, worked=False)
        self.assertEqual(self.used(), 2)
        self.store.loaded(2, worked=False)
        self.assertEqual(self.used(), 1)

    def test_after_going_back_to_an_older_app_old_versions_are_still_refused(self):
        """Catches: a lost state file worked out only from the versions this older app can read."""
        self.install(1)
        newer = Versions(self.store.folder, KEYS, "0.9.0")
        self.install(5, store=newer, edit=lambda raw: raw.update(needs_app="0.9.0"))
        (self.store.folder / card_data_versions.STATE).unlink()
        self.assertEqual(self.used(), 1)
        self.assertFalse(self.store.wanted(read_contents(publish(4)[0], KEYS, APP)))

    def test_a_state_file_that_cannot_be_read_now_is_left_alone(self):
        """Catches: a passing read error taken for a lost file, which would forget what was refused."""
        self.install(1)
        self.store.loaded(1, worked=False)
        state = self.store.folder / card_data_versions.STATE
        before = state.read_bytes()
        with mock.patch.object(card_data_versions.Path, "read_text", side_effect=PermissionError("busy")):
            self.assertIsNone(self.store.in_use())
            with self.assertRaises(DataError):
                self.install(2)
            self.store.loaded(1, worked=True)
        self.assertEqual(state.read_bytes(), before)

    def test_a_lost_or_strange_state_file_is_worked_out_again(self):
        """Catches: a damaged state file losing the card data, opening the door to old versions, or naming a folder."""
        self.install(1)
        self.install(2)
        state = self.store.folder / card_data_versions.STATE
        for text in (None, "", "{}", "[]", '{"active": "../../x", "previous": null, "highest": 2, "refused": {}}',
                     '{"active": true, "previous": null, "highest": 2, "refused": {}}', "[" * 100000):
            state.unlink(missing_ok=True) if text is None else state.write_text(text)
            self.assertEqual(self.used(), 2)
            self.assertFalse(self.store.wanted(read_contents(publish(2)[0], KEYS, APP)))

    def test_two_copies_of_the_app_do_not_install_at_once(self):
        """Catches: two open copies writing the same folder together."""
        with compat.only_one(self.prepared() / card_data_versions.LOCK):
            with self.assertRaisesRegex(DataError, "Another open copy"):
                self.install(1)
        self.install(1)

    def prepared(self):
        self.store.folder.mkdir()
        return self.store.folder


class WhichFiles(TempFolderCase):
    def test_a_synced_version_is_used_only_by_the_installed_app(self):
        """Catches: edits to the source copy's data/ being ignored, or an explicit folder being overruled."""
        store = Versions(self.tmp / "v", KEYS, APP)
        store.install(*publish(1), lambda folder: [])
        with mock.patch.object(paths, "synced_versions", return_value=store), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(paths.CARD_DATA_ENV, None)
            self.assertIsNone(paths._synced())
            with mock.patch.object(paths.compat, "IS_FROZEN", True):
                self.assertEqual(paths._synced(), (1, store.path(1)))
                os.environ[paths.CARD_DATA_ENV] = str(self.tmp)
                self.assertIsNone(paths._synced())

    def test_only_the_listed_files_come_from_it(self):
        """Catches: builds, pictures, scripts or the user's library being looked for (or run, or saved) in a synced
        version. Run apart, because the folders are chosen when the program starts."""
        store = Versions(self.tmp / "home" / "card-data-versions", KEYS)
        store.install(*publish(1, edit=lambda raw: raw.update(needs_app="0.0.1")), lambda folder: [])
        code = ("import sys; from pathlib import Path; from autobattle import compat, signature\n"
                "compat.IS_FROZEN = True; compat.user_data_folder = lambda: Path(sys.argv[1])\n"
                f"signature.PUBLIC_KEYS = ({KEYS[0]},)\n"
                "from autobattle import paths, card_file, card_effects, card_art, custom, library, tavern\n"
                "where = {n: 'synced' if 'card-data-versions' in str(p) else 'own' for n, p in dict(\n"
                "  cards=card_file.DEFAULT_PATH, effects=card_effects.CATALOG_PATH, status=card_effects.STATUS_PATH,\n"
                "  rules=tavern.RULES_FILE, golden=card_art._golden_map_file(card_art.ART_DIR), builds=card_file.BUILDS_DIR,\n"
                "  art=card_art.ART_DIR, scripts=custom.PRIVATE_DIR, library=library.DEFAULT_PATH).items()}\n"
                "print(where, paths.missing_text())")
        env = {k: v for k, v in os.environ.items() if k != paths.CARD_DATA_ENV}
        done = subprocess.run([sys.executable, "-c", code, str(self.tmp / "home")], capture_output=True, text=True,
                              cwd=PROJECT_ROOT, env=env)
        synced, own = ("cards", "effects", "status", "rules", "golden"), ("builds", "art", "scripts", "library")
        self.assertEqual(done.stdout.strip(), str({**dict.fromkeys(synced, "synced"), **dict.fromkeys(own, "own")})
                         + " None", done.stderr)


class TrialLoad(TempFolderCase):
    def folder(self, **changed):
        for name, data in full_files(**changed).items():
            path = self.tmp / card_data_files.BY_NAME[name].place
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return self.tmp

    def test_good_data_loads_and_what_the_loaders_would_forgive_is_found(self):
        """Catches: an update that empties the card list, drops an effect without a word, or brings a program in."""
        self.assertEqual(card_data_check.problems(self.folder()), [])
        script = {"trigger": "deathrattle", "action": "custom", "script": "anything"}
        unknown = {"trigger": "deathrattle", "action": "win_the_game"}
        given = {"trigger": "deathrattle", "action": "grant", "effect": script}
        for words, changed in (
                ("no Battlegrounds minions", {"cards.json.gz": []}), ("no card effects", {"card_effects.json": {"cards": {}}}),
                ("effect script", {"card_effects.json": {"cards": {"FAKE_1": [script]}}}),
                ("effect script", {"card_effects.json": {"cards": {"FAKE_1": [given]}}}),
                ("win_the_game", {"card_effects.json": {"cards": {"FAKE_1": [unknown]}}}),
                ("win_the_game", {"card_effects.json": {"cards": {"FAKE_2": [unknown]}}}),   # not a minion
                ("FAKE_2", {"card_effects.json": {"cards": {"FAKE_2": ["text"]}}}),
                ("rules", {"tavern_rules.json": {}}), ("not a card id", {"golden_to_normal.json": {"A": "../../x"}}),
                ("expected form", {"status.json": []}), ("card file", {"cards.json.gz": b"{"})):
            with self.subTest(words=words):
                found = card_data_check.problems(self.folder(**changed))
                self.assertTrue(found and words in found[0], found)
        (self.folder() / "effects/status.json").unlink()
        self.assertIn("missing", card_data_check.problems(self.tmp)[0])

    def test_the_check_runs_as_its_own_program(self):
        """Catches: the start flag not joined up, or a problem not reaching the app."""
        self.assertEqual(card_data_check.problems_apart(self.folder()), [])
        self.assertIn("no Battlegrounds minions", card_data_check.problems_apart(self.folder(**{"cards.json.gz": []}))[0])
        with mock.patch.object(card_data_check.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)), \
                self.assertRaisesRegex(DataError, "couldn't be checked"):
            card_data_check.problems_apart(self.tmp)
        crashed = subprocess.CompletedProcess([], 1, "", "Traceback")
        with mock.patch.object(card_data_check.subprocess, "run", return_value=crashed), \
                self.assertRaisesRegex(DataError, "couldn't be checked"):   # says nothing about the data
            card_data_check.problems_apart(self.tmp)

    def test_a_failed_start_gives_up_the_version_only_if_the_data_is_at_fault(self):
        """Catches: good card data refused for good because of something in the user's own library."""
        told = []
        with mock.patch.object(paths, "SYNCED", (4, self.folder())), \
                mock.patch.object(paths, "synced_loaded", told.append):
            card_data_check.told_at_start(False)
            self.assertEqual(told, [])
            card_data_check.told_at_start(True)
            (self.tmp / "cards/cards.json").write_text("[]")
            card_data_check.told_at_start(False)
        self.assertEqual(told, [True, False])


if __name__ == "__main__":
    unittest.main()
