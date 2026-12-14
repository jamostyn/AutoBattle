"""Signing in to GitHub with a code, for a GitHub App whose Client ID is public (its "device flow").

The person types a short code on GitHub's own page; the app never sees a password. GitHub then gives a token
that works for about 8 hours and another that can be swapped ONCE for a new pair (about 6 months). ``Session`` is
the only place where they are read, used, replaced or deleted, always under one lock, so two copies of the app
never spend the same one. The pair is kept as one entry in the system's password store, else in memory.

No token is ever in a message, a ``repr``, a log or a file. Nothing about card data here; the Client ID, the
store and the web access are handed in. No window, no waiting: the window asks ``look_once`` again and again.
"""

import http.client
import json
import re
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from . import compat, web
from .models import DataError

CODE_URL = "https://github.com/login/device/code"
TOKEN_URL = "https://github.com/login/oauth/access_token"
PAGE = "https://github.com/login/device"   # where the person types the code; never taken from an answer
BY_CODE = "urn:ietf:params:oauth:grant-type:device_code"
TIMEOUT_S = 20
MAX_ANSWER = 64 * 1024
SOONEST_S, SLOWER_S = 5, 5        # GitHub's least pause between two looks, and what "slow_down" adds
LONGEST_CODE_S = 3600
EARLY_S = 120                     # a token this close to its end is renewed first
LOCK_WAIT_S = 30                  # another copy's renewal takes a second or two
TOKEN = re.compile(r"[A-Za-z0-9_.\-]{10,1000}")
USER_CODE, ERROR = re.compile(r"[A-Z0-9-]{4,20}"), re.compile(r"[a-z_]{1,60}")

NO_INTERNET = "GitHub couldn't be reached. Check your internet connection and try again."
BUSY = "GitHub can't answer right now. Try again later."
ENDED = "You were signed out. Sign in again."
STORE_CLOSED = "This computer's password store couldn't be opened, so the sign-in can't be used right now."
ANY = "*"                         # see Session._behind


class SignInEnded(DataError):
    """There is no sign-in (any more); signing in again is the way on."""


class NoAnswer(DataError):
    """GitHub, or the password store, can't be used right now; nothing has changed."""


@dataclass
class Code:
    """One running sign-in."""
    user_code: str
    until: float
    wait_s: int
    device_code: str = field(repr=False)


@dataclass
class Tokens:
    access: str = field(repr=False)
    access_until: float | None       # None: it doesn't end
    renew: str | None = field(repr=False)   # GitHub alone says when it is over


class Session:
    def __init__(self, client_id, store, lock_file, opener=web.open_url, now=time.time):
        self.client_id, self.store, self.lock_file, self.opener, self.now = client_id, store, lock_file, opener, now
        self._memory = None    # the Tokens this copy last saw
        self.kept = False      # whether they are in the system's store (else they end with the app)
        self._behind = None    # the store couldn't be written: the single-use token it may still hold (ANY: whatever
        #                        it holds) is older than the pair in memory, and must never take its place
        self._closed = False   # the store couldn't be read just now

    # -- asking ------------------------------------------------------------------------------------
    def _ask(self, url, **fields):
        """GitHub's answer as a dict. NoAnswer when there is none."""
        try:
            with self.opener(url, {"Accept": "application/json"}, TIMEOUT_S,
                             form={"client_id": self.client_id, **fields}) as reply:
                data = reply.read(MAX_ANSWER)
        except urllib.error.HTTPError as problem:
            try:
                with problem:
                    data = problem.read(MAX_ANSWER)   # a refusal, its reason as in a good answer
            except (OSError, http.client.HTTPException):
                raise NoAnswer(NO_INTERNET) from None
            if problem.code == 429 or problem.code >= 500:
                raise NoAnswer(BUSY) from None
        except (OSError, http.client.HTTPException):   # no network, a timeout, an answer cut short
            raise NoAnswer(NO_INTERNET) from None
        try:
            answer = json.loads(data)
        except (ValueError, RecursionError):
            answer = None
        if not isinstance(answer, dict):
            raise NoAnswer(BUSY)
        return answer

    @staticmethod
    def _error(answer):
        """The answer's error word ("" for none); anything that isn't a plain word becomes "unknown"."""
        word = answer.get("error")
        return "" if word is None else word if isinstance(word, str) and ERROR.fullmatch(word) else "unknown"

    def start(self):
        """Begin a sign-in -> Code."""
        answer = self._ask(CODE_URL)
        word = self._error(answer)
        user, device = answer.get("user_code"), answer.get("device_code")
        if word or not _fits(USER_CODE, user) or not _fits(TOKEN, device):
            raise NoAnswer(f"GitHub didn't give a sign-in code ({word or 'odd answer'}). Try again later.")
        return Code(user, self.now() + min(_seconds(answer, "expires_in") or 0, LONGEST_CODE_S),
                    max(int(_seconds(answer, "interval") or 0), SOONEST_S), device)

    def look_once(self, code):
        """Did the person finish on GitHub's page? -> None when signed in, else how many seconds to wait before
        looking again. SignInEnded when this code is over."""
        if self.now() >= code.until:
            raise SignInEnded("The code ran out. Sign in again for a new one.")
        with self._alone():   # before asking: GitHub gives the pair once
            return self._look(code)

    def _look(self, code):
        answer = self._ask(TOKEN_URL, device_code=code.device_code, grant_type=BY_CODE)
        word = self._error(answer)
        if word in ("authorization_pending", "slow_down"):
            if word == "slow_down":
                code.wait_s = max(code.wait_s + SLOWER_S, int(_seconds(answer, "interval") or 0))
            return code.wait_s
        if word == "expired_token":
            raise SignInEnded("The code ran out. Sign in again for a new one.")
        if word == "access_denied":
            raise SignInEnded("The sign-in was cancelled on GitHub's page.")
        tokens = None if word else self._tokens(answer)
        if tokens is None:
            raise SignInEnded(f"GitHub refused the sign-in ({word or 'odd answer'}).")
        self._save(tokens, ANY)
        return None

    def _tokens(self, answer):
        """The pair in an answer, or None when it holds no usable token."""
        access, renew = answer.get("access_token"), answer.get("refresh_token")
        if not _fits(TOKEN, access) or (renew is not None and not _fits(TOKEN, renew)):
            return None
        lasts = _seconds(answer, "expires_in")
        return Tokens(access, self.now() + lasts if lasts else None, renew)

    # -- the kept pair: everything below runs under the lock -----------------------------------------
    def _alone(self):
        return _Alone(self.lock_file)

    def _save(self, tokens, older):
        """``older``: the single-use token these replace, or ANY."""
        self._memory = tokens
        try:
            self.kept = bool(self.store.save(json.dumps(asdict(tokens))))
            if not self.kept:
                self.store.delete()   # an older pair left there would only confuse the next start
            self._behind = None
        except OSError:               # written or not, nobody knows: _load looks again
            self.kept = False
            if older == ANY or self._behind is None:
                self._behind = older

    def _load(self):
        """The pair to use, or None. What is in the store counts: another copy may have renewed it, or signed out."""
        try:
            text = self.store.load()
            self._closed = False
        except OSError:
            self._closed = True
            if self._memory is None:
                raise NoAnswer(STORE_CLOSED) from None
            return self._memory
        if self._behind is not None:
            found = _read(text) if text is not None else None
            if self._behind == ANY or (found and found.renew == self._behind):
                self._save(self._memory, self._behind)
                return self._memory
            self._behind, self.kept = None, True   # it was written after all, or another copy changed it since
        if text is not None:
            self.kept, self._memory = True, _read(text)
        elif self.kept:
            self.kept, self._memory = False, None
        return self._memory

    def _forget(self):
        self._memory, self.kept, self._behind = None, False, None
        self.store.delete()

    def signed_in(self):
        with self._alone():
            return self._load() is not None

    def token(self, refused=None):
        """A token that works now, renewed first if need be. ``refused``: the one GitHub just turned down.
        SignInEnded when there is none and none can be had."""
        with self._alone():
            tokens = self._load()
            if tokens is None:
                raise SignInEnded(ENDED)
            fresh = tokens.access_until is None or tokens.access_until - EARLY_S > self.now()
            if fresh and tokens.access != refused:
                return tokens.access
            if tokens.renew is None:
                return self._end()
            if self._closed and self.kept:   # the new pair couldn't be kept, and the old one would be used up
                raise NoAnswer(STORE_CLOSED)
            with ThreadPoolExecutor(1) as helper:   # Python waits for it before it ends: closing the app never
                return helper.submit(self._renew, tokens).result()   # falls between GitHub's answer and the keeping

    def _renew(self, tokens):
        answer = self._ask(TOKEN_URL, grant_type="refresh_token", refresh_token=tokens.renew)
        word = self._error(answer)
        if word == "bad_refresh_token":   # used up (the app stopped before the new pair was kept) or taken back
            return self._end()
        new = None if word else self._tokens(answer)
        if new is None:
            raise NoAnswer(f"GitHub didn't renew the sign-in ({word or 'odd answer'}). Try again later.")
        self._save(new, tokens.renew)   # at once: the old pair is used up
        return new.access

    def _end(self):
        try:
            self._forget()
        except OSError:
            pass
        raise SignInEnded(ENDED)

    def sign_out(self):
        with self._alone():
            try:
                self._forget()
            except OSError as problem:
                raise DataError(f"You are signed out here, but the sign-in couldn't be removed from this computer's "
                                f"password store ({problem}).") from None


_HERE = threading.Lock()   # where the system has no file locks: at least this copy's own threads take turns


class _Alone:
    """The one lock around the pair, for threads and other copies alike. NoAnswer when it stays taken."""

    def __init__(self, lock_file):
        self.lock_file = lock_file

    def __enter__(self):
        try:
            self.lock_file.parent.mkdir(parents=True, exist_ok=True)
            self.held = compat.only_one(self.lock_file, LOCK_WAIT_S)
            self.held.__enter__()
        except BlockingIOError:
            raise NoAnswer("Another open copy of Autobattler Helper is using the sign-in. Try again in a moment.") from None
        except OSError:
            self.held = _HERE
            self.held.__enter__()

    def __exit__(self, *exc):
        return self.held.__exit__(*exc)


def _fits(pattern, value):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def _seconds(answer, name):
    value = answer.get(name)
    return value if type(value) is int and value > 0 else None   # (True is an int too)


def _read(text):
    """The kept pair, or None when the entry isn't one this app wrote."""
    try:
        tokens = Tokens(**json.loads(text))
        if tokens.access_until is not None:
            tokens.access_until + 0
        good = _fits(TOKEN, tokens.access) and (tokens.renew is None or _fits(TOKEN, tokens.renew))
    except (ValueError, TypeError):
        return None
    return tokens if good else None
