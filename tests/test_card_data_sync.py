"""Signing in to GitHub, the kept token, fetching card data and what the window shows. Everything against a made-up
GitHub and a made-up password store (made_up_github.py); throwaway keys; temp folders; no window."""

import json
import os
import subprocess
import sys
import threading
import traceback
import unittest
import uuid
from pathlib import Path
from unittest import mock

from autobattle import card_data_source, card_data_sync as sync, compat, daily, github_sign_in, secret_store, web
from autobattle.card_data_versions import Versions
from autobattle.github_sign_in import NoAnswer, Session, SignInEnded
from autobattle.gui import card_data_window as window
from autobattle.models import DataError
from tests.helpers import TempFolderCase
from tests.made_up_github import GitHub, Store
from tests.test_card_data_versions import APP, KEYS, publish


class Case(TempFolderCase):
    def setUp(self):
        super().setUp()
        self.github, self.store = GitHub(), Store()
        self.session = self.new_session()

    def new_session(self):
        """As a new start of the app: nothing in memory."""
        return Session("made-up-client", self.store, self.tmp / "lock", self.github.opener, self.github.now)

    def sign_in(self):
        self.github.approved = True
        self.assertIsNone(self.session.look_once(self.session.start()))

    def kept(self):
        return json.loads(self.store.text)


class SigningIn(Case):
    def test_the_whole_way_with_a_code(self):
        """Catches: asking faster than GitHub allows, taking "not yet" for an error, or a sign-in that isn't kept."""
        code = self.session.start()
        self.assertEqual((code.user_code, code.wait_s), ("ABCD-1234", 5))
        self.assertEqual(self.session.look_once(code), 5)
        self.github.word = "slow_down"
        self.assertEqual(self.session.look_once(code), 10)
        self.github.word, self.github.approved = "", True
        self.assertFalse(self.session.signed_in())
        self.assertIsNone(self.session.look_once(code))
        self.assertTrue(self.session.signed_in() and self.session.kept)
        self.assertEqual(self.new_session().token(), self.session.token())   # the next start needs no code

    def test_a_sign_in_that_does_not_work_out_says_why(self):
        """Catches: waiting for ever on a dead code, or a crash on an answer in another form."""
        code = self.session.start()
        for word, words in (("access_denied", "cancelled"), ("expired_token", "ran out"), ("device_flow_disabled", "refused"),
                            ("<b>odd", "unknown"), (["x"], "unknown")):
            self.github.word = word
            with self.subTest(word=word), self.assertRaisesRegex(SignInEnded, words):
                self.session.look_once(code)
            with self.assertRaises(NoAnswer):
                self.session.start()
        self.github.word = ""
        for answer in (b"", b"[]", b"<html>", b"{}", b'{"access_token": "a b"}', b'{"access_token": 5}'):
            with mock.patch.object(self.github, "_form", return_value=answer), self.assertRaises(DataError):
                self.session.look_once(code)
            with mock.patch.object(self.github, "_form", return_value=answer), self.assertRaises(NoAnswer):
                self.session.start()
        self.github.time += 901
        with self.assertRaisesRegex(SignInEnded, "ran out"):
            self.session.look_once(code)
        self.assertIsNone(self.store.text)

    def test_the_token_is_renewed_once_and_the_new_pair_is_kept(self):
        """Catches: an 8-hour token used past its end, or the single-use one spent twice."""
        self.sign_in()
        first = self.session.token()
        self.assertEqual(self.session.token(), first)
        self.github.time += 28800 - 60   # nearly over: renewed before it fails
        second = self.session.token()
        self.assertNotEqual(second, first)
        self.assertEqual(self.kept()["access"], second)
        self.assertEqual(self.new_session().token(), second)
        self.assertNotEqual(self.session.token(refused=second), second)   # GitHub turned it down early
        self.github.time += 15897600     # six months later: GitHub says whether it is over, not this computer's clock
        self.assertTrue(self.session.token())
        self.github.time += 15897600
        self.github.renews.clear()
        with self.assertRaises(SignInEnded):
            self.session.token()
        self.assertIsNone(self.store.text)

    def test_two_copies_at_once_spend_the_single_use_token_once(self):
        """Catches: the second copy (or thread) sending the used-up one and signing the person out."""
        self.sign_in()
        self.github.time += 30000
        sessions, got = [self.new_session() for _ in range(4)], []
        threads = [threading.Thread(target=lambda s=s: got.append(s.token())) for s in sessions]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        self.assertEqual((len(got), len(set(got)), self.github.made), (4, 1, 2))

    def test_stopped_between_the_answer_and_the_keeping(self):
        """Catches: an endless error, or anything lost but the sign-in, after the app stopped at the worst moment."""
        self.sign_in()
        self.github.time += 30000
        with mock.patch.object(self.store, "save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.session.token()
        again = self.new_session()
        with self.assertRaises(SignInEnded):   # GitHub has used it up
            again.token()
        self.sign_in()                         # the same when the answer itself is lost on the way
        self.github.time += 30000
        self.github.cut_short = True
        with self.assertRaises(NoAnswer):
            self.session.token()
        self.github.cut_short = False
        with self.assertRaises(SignInEnded):
            self.session.token()
        self.assertFalse(again.signed_in())
        self.session = again
        self.sign_in()                          # and signing in again is all it takes
        self.assertTrue(again.token())

    def test_closing_the_app_during_a_renewal_loses_nothing(self):
        """Catches: the app ending between GitHub's answer and the keeping, which signs the person out."""
        script = """if True:
            import pathlib, sys, threading, time
            from autobattle.github_sign_in import Session
            from tests.made_up_github import GitHub, Store
            github, store, folder, saving = GitHub(), Store(), pathlib.Path(sys.argv[1]), threading.Event()
            github.approved = True
            session = Session("made-up-client", store, folder / "lock", github.opener, github.now)
            session.look_once(session.start())
            github.time += 30000
            def save(secret):
                saving.set()
                time.sleep(0.3)
                (folder / "kept").write_text("yes")
                return True
            store.save = save
            threading.Thread(target=session.token, daemon=True).start()   # as widgets.in_background does
            saving.wait(10)
        """
        subprocess.run([sys.executable, "-c", script, str(self.tmp)], cwd=Path(__file__).parents[1], timeout=30, check=True)
        self.assertTrue((self.tmp / "kept").exists())

    def test_a_store_that_locks_during_a_renewal_loses_nothing(self):
        """Catches: the used-up pair left in a locked Keychain taking the place of the good one once it opens."""
        self.sign_in()
        self.github.time += 30000
        self.store.fails = True
        with self.assertRaisesRegex(NoAnswer, "password store"):   # can't be read: nothing is spent
            self.session.token()
        self.assertEqual(self.github.made, 1)
        self.store.fails = False
        with mock.patch.object(self.store, "save", side_effect=OSError("locked")):   # it locks after the answer
            second = self.session.token()
            self.assertEqual(self.session.token(), second)
        self.assertNotEqual(self.kept()["access"], second)
        self.assertEqual(self.session.token(), second)
        self.assertEqual((self.kept()["access"], self.session.kept), (second, True))   # kept after all
        self.github.time += 30000
        self.assertTrue(self.new_session().token())

        def kept_but_unsure(secret):
            self.store.text = secret
            raise OSError("no answer")
        self.github.time += 30000
        with mock.patch.object(self.store, "save", kept_but_unsure):
            third = self.session.token()
        self.assertEqual((self.session.token(), self.new_session().token()), (third, third))
        self.store.fails = True            # a new sign-in while it is locked wins over whatever is in there
        self.sign_in()
        self.store.fails = False
        newest = self.session.token()
        self.assertEqual((self.kept()["access"], self.github.good), (newest, {newest}))

    def test_a_busy_or_missing_lock_never_costs_a_finished_sign_in(self):
        """Catches: GitHub's one answer fetched and then dropped, or no sign-in at all where files can't be locked."""
        code, self.github.approved = self.session.start(), True
        with compat.only_one(self.tmp / "lock"), mock.patch.object(github_sign_in, "LOCK_WAIT_S", 0), \
                self.assertRaisesRegex(NoAnswer, "Another open copy"):
            self.session.look_once(code)
        self.assertEqual(self.github.made, 0)
        with mock.patch.object(compat, "_locked", side_effect=OSError("not supported")):
            self.assertIsNone(self.session.look_once(code))
            self.assertTrue(self.session.token())

    def test_no_internet_never_ends_a_sign_in(self):
        """Catches: people having to sign in again after a day offline or a bad hour at GitHub."""
        self.sign_in()
        self.github.time += 30000
        kept = self.store.text
        self.github.offline = True
        with self.assertRaises(NoAnswer):
            self.session.token()
        self.github.offline = False
        for status in ((500, {}), (503, {}), (429, {})):
            self.github.status = status
            with self.assertRaises(NoAnswer):
                self.session.token()
        self.github.status, self.github.word = None, "incorrect_client_credentials"
        with self.assertRaises(NoAnswer):
            self.session.token()
        self.github.word = ""
        self.assertEqual(self.store.text, kept)
        self.assertTrue(self.session.token())

    def test_without_a_password_store_the_sign_in_lasts_until_the_app_closes(self):
        """Catches: a token written somewhere else instead, or no way to use the feature there."""
        self.store.works = False
        self.sign_in()
        self.assertTrue(self.session.signed_in() and self.session.token() and not self.session.kept)
        self.github.time += 30000
        self.assertTrue(self.session.token())
        self.assertFalse(self.new_session().signed_in())

    def test_a_store_that_is_locked_now_is_not_a_sign_out(self):
        """Catches: a locked Keychain taken for "signed out", or the pair thrown away."""
        self.sign_in()
        kept, self.store.fails = self.store.text, True
        self.assertTrue(self.session.token())
        with self.assertRaisesRegex(NoAnswer, "password store"):
            self.new_session().signed_in()
        with self.assertRaisesRegex(DataError, "couldn't be removed"):
            self.session.sign_out()
        self.store.fails = False
        self.assertEqual(self.store.text, kept)
        self.store.text = "something another program wrote"
        self.assertFalse(self.new_session().signed_in())

    def test_signing_out_reaches_every_copy(self):
        """Catches: a token left behind after signing out."""
        self.sign_in()
        other = self.new_session()
        self.assertTrue(other.token())
        self.session.sign_out()
        self.assertIsNone(self.store.text)
        self.assertFalse(self.session.signed_in() or other.signed_in())

    def test_no_token_in_any_message_or_file(self):
        """Catches: a token in an error text, a trace, a printed object or a file of the app."""
        self.sign_in()
        self.github.time += 30000
        texts = [repr(self.session.start()), repr(self.session._memory), repr(self.session._load())]
        for setting in ({"offline": True}, {"cut_short": True}, {"status": (500, {})}, {"word": "odd"}, {"word": "bad_refresh_token"}):
            for name, value in setting.items():
                before = getattr(self.github, name)
                setattr(self.github, name, value)
                try:
                    self.session.token()
                except DataError as problem:
                    texts.append("".join(traceback.format_exception(problem)))
                setattr(self.github, name, before)
        self.assertEqual(len(texts), 8)
        texts += [p.read_text(errors="replace") for p in self.tmp.rglob("*") if p.is_file()]
        for secret in ("ghu_", "ghr_", "device0123"):
            self.assertFalse([t for t in texts if secret in t])


class WhereTokensGo(unittest.TestCase):
    def test_a_token_goes_to_one_place_and_never_along_a_redirect(self):
        """Catches: a redirect, or a wrong address, handing a person's token to another server."""
        token = {"Authorization": "Bearer x"}
        for url in ("https://github.com/a", "https://api.github.com.evil.example/", "http://api.github.com/a"):
            with self.assertRaises(web.UnsafeAddress):
                web.prepare(url, token)
        with self.assertRaises(web.UnsafeAddress):
            web.prepare("https://github.com/a", {"authorization": "Bearer x"})
        for headers, form, rule in ((token, None, web.NoRedirects), ({}, {"refresh_token": "x"}, web.NoRedirects),
                                    ({}, None, web.CheckedRedirects)):
            request, redirects = web.prepare("https://api.github.com/a", headers, form)
            self.assertIs(redirects, rule)
        self.assertIsNone(web.NoRedirects().redirect_request(request, None, 302, "", {}, "https://api.github.com/b"))


class Published(Case):
    def setUp(self):
        super().setUp()
        self.versions = Versions(self.tmp / "versions", KEYS, APP)
        self.problems = []
        self.sign_in()

    def publish(self, version, **changed):
        blobs = {}

        def number_them(raw):
            for n, (name, entry) in enumerate(raw["files"].items()):
                entry["blob"] = f"{n:040x}"
                blobs[name] = entry["blob"]
        signed, files = publish(version, edit=number_them, **changed)
        self.github.files = {"contents/contents.signed": signed, **{f"git/blobs/{blobs[n]}": d for n, d in files.items()}}

    def sync(self, in_use=None):
        return sync.CardDataSync(self.session, self.versions, in_use, lambda folder: self.problems, self.github.opener,
                                 self.tmp / "stamp.json", self.github.now)

    def check(self, in_use=None):
        return self.sync(in_use).check().kind


class Fetching(Published):
    def test_new_card_data_is_fetched_once_and_waits_for_the_next_start(self):
        """Catches: the wrong repository asked, files fetched again and again, or "up to date" while it waits."""
        self.publish(3)
        with mock.patch.multiple(card_data_source, OWNER="made-up-owner", REPOSITORY="cards"):
            result = self.sync().check()
        self.assertEqual((result.kind, result.news), (sync.READY, ("Made-up change",)))
        self.assertIn("Card data 3", result.text)
        self.assertEqual(self.versions.in_use()[0], 3)
        addresses = [a for a, _, form in self.github.asked if form is None]
        self.assertEqual(len(addresses), 6)
        self.assertTrue(all(a.startswith("https://api.github.com/repos/made-up-owner/cards/") for a in addresses))
        self.assertEqual((self.check(), self.check(in_use=3)), (sync.READY, sync.UP_TO_DATE))
        self.assertEqual(len([1 for _, _, form in self.github.asked if form is None]), 8)
        self.publish(2)
        self.assertEqual(self.check(in_use=3), sync.UP_TO_DATE)

    def test_every_trouble_has_its_own_answer_and_the_card_data_stays(self):
        """Catches: an error window at start, access taken away shown as "no internet", or card data lost by any of it."""
        self.publish(1)
        self.check()
        self.publish(2)
        for setting, kind in (({"offline": True}, sync.TRY_LATER), ({"cut_short": True}, sync.TRY_LATER),
                              ({"cut_off": True}, sync.TRY_LATER),
                              ({"no_access": True}, sync.NO_ACCESS), ({"status": (403, {})}, sync.NO_ACCESS),
                              ({"status": (403, {"x_ratelimit_remaining": "0"})}, sync.TRY_LATER),
                              ({"status": (403, {"retry_after": "60"})}, sync.TRY_LATER), ({"status": (502, {})}, sync.TRY_LATER),
                              ({"status": (302, {"Location": "https://evil.example/"})}, sync.NOT_USED)):
            name, value = next(iter(setting.items()))
            before = getattr(self.github, name)
            setattr(self.github, name, value)
            with self.subTest(setting=setting):
                self.assertEqual(self.check(1), kind)
                self.assertEqual(self.versions.in_use()[0], 1)
            setattr(self.github, name, before)
        self.assertTrue(self.session.signed_in())
        self.assertEqual(self.check(1), sync.READY)

    def test_wrong_or_unusable_files_are_not_used(self):
        """Catches: a swapped, oversized or unsigned file, or data for a newer app, getting in or ending the sign-in."""
        self.publish(1)
        good = dict(self.github.files)
        for end in good:
            for data in (b"", good[end] + b"x", b"x" * len(good[end])):
                self.github.files = {**good, end: data}
                with self.subTest(end=end, size=len(data)):
                    self.assertEqual(self.check(), sync.NOT_USED)
        self.github.files = {"contents/contents.signed": publish(1, edit=lambda raw: raw.update(needs_app="9.0.0"))[0]}
        result = self.sync().check()
        self.assertEqual(result.kind, sync.NEWER_APP)
        self.assertIn("9.0.0", result.text)
        self.github.files, self.problems = good, ["odd effect"]
        self.assertEqual((self.check(), self.check()), (sync.NOT_USED, sync.NOT_USED))   # and not fetched twice
        self.assertIsNone(self.versions.in_use())
        self.assertTrue(self.session.signed_in())

    def test_a_token_github_turns_down_is_renewed_and_only_then_the_sign_in_ends(self):
        """Catches: a sign-in thrown away over a refused token (or a bad hour at GitHub), or that token sent for ever."""
        self.publish(1)
        self.github.good.clear()
        self.assertEqual(self.check(), sync.READY)
        self.github.good.clear()
        self.github.renews.clear()           # taken back on GitHub
        self.assertEqual(self.check(), sync.SIGNED_OUT)
        self.assertFalse(self.session.signed_in())
        self.sign_in()
        asked = len(self.github.asked)
        with mock.patch.object(self.github, "_file", side_effect=lambda url, _: self.github._error(url, 401)):
            self.assertEqual(self.check(), sync.TRY_LATER)      # the new one turned down too: not the person's doing
        self.assertEqual(len(self.github.asked) - asked, 3)
        self.assertTrue(self.session.signed_in())
        self.assertEqual(self.check(1), sync.UP_TO_DATE)

    def test_at_most_one_look_a_day_once_github_answered(self):
        """Catches: GitHub asked at every start, or a day without looking because the internet was off."""
        self.publish(1)
        self.github.offline = True
        self.check()
        self.assertTrue(self.sync().due())
        self.github.offline = False
        self.check()
        self.assertFalse(self.sync().due())
        self.github.time += daily.EVERY_S
        self.assertTrue(self.sync().due())


class Root:
    """Stands in for the main window: ``later`` holds what waits for its time."""

    def __init__(self):
        self.later, self.copied = [], ""

    def after(self, ms, run):
        self.later.append((ms, run))

    def clipboard_clear(self):
        self.copied = ""

    def clipboard_append(self, text):
        self.copied += text


class WhatTheWindowShows(Published):
    """The states behind the window, without drawing it."""

    def setUp(self):
        super().setUp()
        self.session.sign_out()
        self.github.approved = False
        self.root, self.said, self.pages, self.held = Root(), [], [], None
        self.updates = self.new_updates()

    def new_updates(self):
        def background(_, work, done):
            if self.held is not None:
                self.held.append((work, done))
                return
            self.finish(work, done)

        def dialog(_, title, make):
            return mock.Mock()
        updates = window.CardDataUpdates(self.root, self.said.append, self.session, self.sync(), background, dialog,
                                         self.pages.append)
        updates.content = None
        real = updates.open

        def opened():
            updates.content, updates._destroy = mock.Mock(), lambda: None
            real()
        updates.open = opened
        return updates

    @staticmethod
    def finish(work, done):
        try:
            value, error = work(), None
        except DataError as problem:
            value, error = None, problem
        done(value, error)

    def press(self, label):
        self.assertIn(label, self.updates.view.buttons)
        self.assertFalse(self.updates.view.busy)
        self.updates.actions[label]()

    def wait(self):
        ms, run = self.root.later.pop(0)
        self.github.time += ms / 1000
        run()

    def test_from_signed_out_to_new_card_data(self):
        """Catches: a step of the way that leads nowhere, or the person left without the next button."""
        self.publish(4)
        self.updates.open()
        self.assertEqual(self.updates.view.buttons, (window.SIGN_IN, window.CLOSE))
        self.press(window.SIGN_IN)
        self.assertEqual((self.updates.view.code, self.updates.view.buttons[0]), ("ABCD-1234", window.COPY))
        self.press(window.COPY)
        self.press(window.PAGE)
        self.assertEqual((self.root.copied, self.pages), ("ABCD-1234", ["https://github.com/login/device"]))
        self.wait()
        self.github.offline = True      # a moment without internet doesn't end it
        self.wait()
        self.github.offline, self.github.approved = False, True
        self.wait()
        self.assertEqual(self.updates.view.buttons, (window.CHECK, window.SIGN_OUT, window.CLOSE))
        self.assertIn("Card data 4 is ready", self.updates.view.text)
        self.assertIn("Made-up change", self.updates.view.text)
        self.assertIn("Card data 4 is ready", self.said[-1])
        self.press(window.SIGN_OUT)
        self.assertEqual(self.updates.view.buttons, (window.SIGN_IN, window.CLOSE))
        self.assertEqual((self.session.signed_in(), self.versions.in_use()[0], self.root.later), (False, 4, []))

    def test_giving_up_the_code_ends_it(self):
        """Catches: the app asking GitHub on after the window closed, or signing in someone who cancelled."""
        for leave in (window.CANCEL, window.CLOSE):
            self.updates.open()
            self.press(window.SIGN_IN)
            asked = len(self.github.asked)
            self.updates.actions[leave]()
            self.wait()
            self.assertEqual((len(self.github.asked), self.root.later), (asked, []))
        self.updates.open()
        self.press(window.SIGN_IN)
        self.held, self.github.approved = [], True
        self.wait()
        self.press(window.CANCEL)           # while GitHub is being asked, and it says yes
        held, self.held = self.held, None
        self.finish(*held[0])
        self.assertFalse(self.session.signed_in())
        self.assertIsNone(self.store.text)

    def test_closed_and_opened_again_while_a_code_is_fetched(self):
        """Catches: the first window's code flashing up in the second, or asked for on without anyone seeing it."""
        self.updates.open()
        self.held = []
        self.press(window.SIGN_IN)
        self.updates.actions[window.CLOSE]()
        self.updates.open()
        held, self.held = self.held, None
        self.finish(*held[0])          # the late code, then the second opening's own look
        self.assertEqual(self.updates.view.buttons, (window.SIGN_IN, window.CLOSE))
        self.assertEqual((self.updates.view.code, self.root.later), ("", []))

    def test_signing_out_while_another_copy_is_busy_says_so(self):
        """Catches: "signed out" on screen while the sign-in is still there."""
        self.sign_in()
        self.updates.open()
        with mock.patch.object(self.session, "sign_out", side_effect=NoAnswer("busy")):
            self.press(window.SIGN_OUT)
        self.assertIn("busy", self.updates.view.text)
        self.assertEqual(self.updates.view.buttons, (window.CHECK, window.SIGN_OUT, window.CLOSE))

    def test_a_code_that_runs_out_leads_back_to_the_start(self):
        self.updates.open()
        self.press(window.SIGN_IN)
        self.github.time += 1000
        self.wait()
        self.assertEqual(self.updates.view.buttons, (window.SIGN_IN, window.CLOSE))
        self.assertIn("ran out", self.updates.view.text)

    def test_at_start_only_signed_in_people_are_looked_after_and_only_news_is_said(self):
        """Catches: people without an invitation seeing notices or the app asking GitHub for them."""
        self.publish(1)
        asked = len(self.github.asked)
        self.updates.quiet_check()
        self.assertEqual((self.said, len(self.github.asked)), ([], asked))
        self.sign_in()
        for setting, said in (("offline", []), ("no_access", []), (None, ["Card data 1 is ready"])):
            with self.subTest(setting=setting):
                if setting:
                    setattr(self.github, setting, True)
                self.github.time += daily.EVERY_S / 4   # (a token lasts 8 hours: no renewal in between)
                (self.tmp / "stamp.json").unlink(missing_ok=True)
                self.updates.quiet_check()
                self.assertEqual([t[:len(said[0])] if said else t for t in self.said], said)
                if setting:
                    setattr(self.github, setting, False)
        self.updates.quiet_check()                      # the same day: nothing is asked
        self.assertEqual(len(self.said), 1)
        self.updates.open()
        self.assertIn("Card data 1 is ready", self.updates.view.text)
        self.github.time += daily.EVERY_S
        self.github.renews.clear()
        self.updates.quiet_check()
        self.assertEqual(self.said[-1], window.SIGNED_OUT_NOTE)

    def test_every_button_has_its_action(self):
        self.assertEqual(set(self.updates.actions), {window.SIGN_IN, window.CHECK, window.SIGN_OUT, window.COPY,
                                                     window.COPIED, window.PAGE, window.CANCEL, window.CLOSE})


class NotSetUp(unittest.TestCase):
    def test_nothing_shows_until_every_name_and_the_key_are_there(self):
        """Catches: a release in between showing a sign-in that can't work, or a source copy using synced data."""
        full = {"CLIENT_ID": "x", "OWNER": "x", "REPOSITORY": "x"}
        with mock.patch.object(card_data_source.paths, "may_sync", return_value=True), \
                mock.patch.object(card_data_source.signature, "PUBLIC_KEYS", (1,)):
            for missing in full:
                with mock.patch.multiple(card_data_source, **{**full, missing: ""}):
                    self.assertFalse(card_data_source.set_up())
            with mock.patch.multiple(card_data_source, **full):
                self.assertTrue(card_data_source.set_up())
                with mock.patch.object(card_data_source.signature, "PUBLIC_KEYS", ()):
                    self.assertFalse(card_data_source.set_up())
                with mock.patch.object(card_data_source.paths, "may_sync", return_value=False):
                    self.assertFalse(card_data_source.set_up())


class PasswordStores(unittest.TestCase):
    def test_the_secret_never_goes_on_a_command_line(self):
        """Catches: the token readable by every program that lists the running ones (Mac)."""
        calls = []

        def run(command, **options):
            calls.append((command, options.get("input")))
            return mock.Mock(returncode=0, stdout=secret_store._plain('{"a": "ghu_x"}') + "\n")
        with mock.patch.object(secret_store.subprocess, "run", run):
            self.assertTrue(secret_store.MacStore().save('{"a": "ghu_x"}'))
        self.assertIn(secret_store._plain('{"a": "ghu_x"}'), calls[0][1])
        self.assertNotIn(secret_store._plain('{"a": "ghu_x"}'), " ".join(" ".join(c) for c, _ in calls))

    def test_nothing_kept_and_cannot_be_read_are_told_apart(self):
        for code, kept in ((secret_store.NOT_FOUND, None), (36, OSError)):
            with mock.patch.object(secret_store.subprocess, "run", return_value=mock.Mock(returncode=code, stdout="")):
                if kept is None:
                    self.assertIsNone(secret_store.MacStore().load())
                else:
                    self.assertRaises(OSError, secret_store.MacStore().load)

    @unittest.skipUnless(os.environ.get("GITHUB_ACTIONS") and (compat.IS_MAC or compat.IS_WIN),
                         "the system's real password store is only touched on GitHub's own test computers")
    def test_the_real_store_keeps_and_forgets(self):
        """Catches: a wrong call to the Keychain or the Credential Manager."""
        store = type(secret_store.for_this_computer())(f"autobattler-helper-test-{uuid.uuid4()}")
        self.addCleanup(store.delete)
        self.assertIsNone(store.load())
        for secret in ('{"access": "ghu_made-up", "renew": null}', "x" * 1200):
            self.assertTrue(store.save(secret))
            self.assertEqual(store.load(), secret)
        store.delete()
        store.delete()
        self.assertIsNone(store.load())


if __name__ == "__main__":
    unittest.main()
