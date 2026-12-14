"""Fetching the newest published card data for a signed-in person and putting it in place for the next start.

It asks GitHub for the signed contents list and the files it names, hands the bytes to ``Versions.install``
(which checks everything again and switches whole or not at all), and answers with one ``Result``: what is
expected to go wrong (no internet, no access, a sign-in that ended) is an answer, not an error. What is in use
stays in use whatever happens. No window.
"""

import http.client
import urllib.error
from dataclasses import dataclass

from . import card_data_check, card_data_source, daily, paths, web
from .card_data_contents import CONTENTS_NAME, MAX_BYTES, NeedsNewerApp, read_contents
from .github_sign_in import BUSY, NO_INTERNET, NoAnswer, SignInEnded
from .models import DataError

TIMEOUT_S = 30
RAW = "application/vnd.github.raw+json"   # the file itself instead of a description of it
STAMP = "card_data_check.json"

UP_TO_DATE, READY, SIGNED_OUT, NO_ACCESS, TRY_LATER, NEWER_APP, NOT_USED = (
    "up to date", "ready", "signed out", "no access", "try later", "newer app", "not used")
NO_ACCESS_TEXT = ("This GitHub account can't see the card data. If you were invited, open GitHub's invitation email "
                  "and accept it, then check again. Otherwise ask the person who runs the updates.")


@dataclass(frozen=True)
class Result:
    kind: str
    text: str
    news: tuple = ()


class _NoAccess(DataError):
    pass


class CardDataSync:
    """``session``: github_sign_in.Session; ``versions``: card_data_versions.Versions; ``in_use``: the number of
    the synced version this run uses, or None. The rest: for tests."""

    def __init__(self, session, versions, in_use=None, problems=card_data_check.problems_apart, opener=web.open_url,
                 stamp=None, now=None):
        self.session, self.versions, self.in_use = session, versions, in_use
        self.problems, self.opener, self.now = problems, opener, now
        self._stamp = stamp

    @property
    def stamp(self):
        return self._stamp or paths.state_path(STAMP)

    def due(self):
        return daily.is_due(self.stamp, self.now and self.now())

    def check(self):
        """Look, fetch and install -> Result. Takes as long as the download; call it off the window's thread."""
        try:
            result = self._check()
        except NoAnswer as problem:   # not counted as today's check: the next start looks again
            return Result(TRY_LATER, str(problem))
        except SignInEnded as problem:
            result = Result(SIGNED_OUT, str(problem))
        except _NoAccess:
            result = Result(NO_ACCESS, NO_ACCESS_TEXT)
        except NeedsNewerApp as problem:
            result = Result(NEWER_APP, f"{problem} Use Help > Check for updates. The card data you have stays in use.")
        except DataError as problem:
            result = Result(NOT_USED, str(problem))
        daily.record(self.stamp, self.now and self.now())
        return result

    def _check(self):
        signed = self._get(f"contents/{CONTENTS_NAME}", MAX_BYTES)
        contents = read_contents(signed, self.versions.keys, self.versions.app)
        try:
            if not self.versions.wanted(contents):
                return self._nothing_new(contents)
        except OSError as problem:
            raise DataError(f"The card data on this computer couldn't be read ({problem}).") from None
        files = {name: self._get(f"git/blobs/{entry.blob}", entry.size) for name, entry in contents.files.items()}
        self.versions.install(signed, files, self.problems)
        return self._ready(contents)

    def _ready(self, contents):
        return Result(READY, f"Card data {contents.version} is ready. It is used the next time you open the app.",
                      contents.news)

    def _nothing_new(self, contents):
        active = self.versions.state()["active"]
        if active is not None and contents.version <= active:
            return self._ready(contents) if active == contents.version != self.in_use else \
                Result(UP_TO_DATE, "Your card data is up to date.")
        return Result(NOT_USED, f"Card data {contents.version} didn't work with this version of the app, so the card "
                                "data you have stays in use. The next one will be tried again.")

    def _get(self, what, largest):
        """One file from the repository, at most ``largest`` bytes. A token GitHub turns down is
        renewed once; a new one turned down too is GitHub's trouble (access taken back shows at the renewal)."""
        url = f"https://api.github.com/repos/{card_data_source.OWNER}/{card_data_source.REPOSITORY}/{what}"
        token = self.session.token()
        for last_try in (False, True):
            try:
                with self.opener(url, {"Accept": RAW, "Authorization": f"Bearer {token}"}, TIMEOUT_S) as reply:
                    data = reply.read(largest + 1)
                if len(data) > largest:
                    raise DataError("GitHub sent a larger file than was published, so it was refused.")
                if getattr(reply, "length", None):   # Python gives a cut-short file without an error
                    raise NoAnswer(NO_INTERNET)
                return data
            except urllib.error.HTTPError as problem:
                problem.close()
                if problem.code == 401 and not last_try:
                    token = self.session.token(refused=token)
                elif problem.code in (401, 429) or problem.code >= 500 or _too_often(problem):
                    raise NoAnswer(BUSY) from None
                elif problem.code in (403, 404):   # GitHub says "not found" for what an account may not see
                    raise _NoAccess() from None
                else:
                    raise DataError(f"GitHub gave an answer the app doesn't know (code {problem.code}).") from None
            except (OSError, http.client.HTTPException):   # no network, a timeout, an answer cut short
                raise NoAnswer(NO_INTERNET) from None


def _too_often(problem):
    headers = problem.headers or {}
    return problem.code == 403 and (headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers)
