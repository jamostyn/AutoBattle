"""A made-up GitHub for tests: it answers what the app asks, in memory. Nothing here reaches the network."""

import http.client
import io
import json
import time
import urllib.error
from email.message import Message
from urllib.parse import urlencode

from autobattle import web


class Store:
    """A made-up password store. ``fails``: it can't be read or written now."""

    def __init__(self, works=True):
        self.text, self.works, self.fails = None, works, False

    def _check(self):
        if self.fails:
            raise OSError("locked")

    def load(self):
        self._check()
        return self.text

    def save(self, secret):
        self._check()
        self.text = secret if self.works else None
        return self.works

    def delete(self):
        self._check()
        self.text = None


class _Wire:
    def __init__(self, data):
        self.data = data

    def makefile(self, *_):
        return io.BytesIO(self.data)


def cut_off(answer):
    """A real reply whose connection ends half-way through the file."""
    reply = http.client.HTTPResponse(_Wire(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(answer)
                                           + answer[:len(answer) // 2]))
    reply.begin()
    return reply


class GitHub:
    """``opener`` takes the place of web.open_url, with the same address rules. Tokens are used up as GitHub does."""

    def __init__(self, files=None):
        self.files = files or {}           # address ending -> bytes
        self.time = 1_000_000.0
        self.asked = []                    # (address, headers, form)
        self.approved, self.word = False, ""   # did the person type the code; an error to answer with instead
        self.good, self.renews = set(), set()
        self.offline = self.no_access = self.cut_short = self.cut_off = False
        self.status = None
        self.made = 0

    def now(self):
        return self.time

    def pair(self):
        self.made += 1
        access, renew = f"ghu_madeup{self.made:06}", f"ghr_madeup{self.made:06}"
        self.good, self.renews = {access}, {renew}
        return {"access_token": access, "expires_in": 28800, "refresh_token": renew,
                "refresh_token_expires_in": 15897600, "token_type": "bearer", "scope": ""}

    def _error(self, url, code, body=b"{}", **headers):
        sent = Message()
        for name, value in headers.items():
            sent[name.replace("_", "-")] = value
        raise urllib.error.HTTPError(url, code, "made up", sent, io.BytesIO(body))

    def opener(self, url, headers, timeout, form=None):
        web.prepare(url, headers, form)   # the real rules: a wrong place or a token on its way elsewhere fails here
        self.asked.append((url, headers, form))
        if self.offline:
            raise urllib.error.URLError("no route")
        if self.status:
            code, sent = self.status
            self._error(url, code, **sent)
        answer = self._form(url, form) if form else self._file(url, headers)
        reply = cut_off(answer) if self.cut_off else io.BytesIO(answer)
        if self.cut_short:
            def broken(*_):
                raise http.client.IncompleteRead(answer[:3])
            reply.read = broken
        return reply

    def _form(self, url, form):
        assert form["client_id"] == "made-up-client" and "client_secret" not in form and urlencode(form)
        if self.word:
            return json.dumps({"error": self.word, "interval": 9}).encode()
        if url.endswith("/login/device/code"):
            return json.dumps({"device_code": "device0123456789", "user_code": "ABCD-1234", "expires_in": 900,
                               "interval": 5, "verification_uri": "https://evil.example/"}).encode()
        assert url.endswith("/login/oauth/access_token")
        if form["grant_type"] == "refresh_token":
            good = form["refresh_token"] in self.renews
            time.sleep(0.05)   # as a real answer: another copy asking meanwhile would spend the same one
            return json.dumps(self.pair() if good else {"error": "bad_refresh_token"}).encode()
        assert form["device_code"] == "device0123456789"
        return json.dumps(self.pair() if self.approved else {"error": "authorization_pending"}).encode()

    def _file(self, url, headers):
        if headers["Authorization"].removeprefix("Bearer ") not in self.good:
            self._error(url, 401)
        found = None if self.no_access else next((d for end, d in self.files.items() if url.endswith("/" + end)), None)
        return found if found is not None else self._error(url, 404)
