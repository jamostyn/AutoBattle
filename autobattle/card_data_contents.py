"""The signed contents list of one published card-data version: reading and checking it.

The file (``CONTENTS_NAME``) is the signature in hex on the first line, then the list itself as JSON:

    {"schema": 1, "version": 12, "date": "2026-12-13", "game_build": 258741, "needs_app": "0.2.0",
     "news": ["..."], "files": {"cards.json.gz": {"size": .., "sha256": "..", "blob": "..",
                                                  "full_size": .., "full_sha256": ".."}, ...}}

``size`` / ``sha256`` are the file as published, ``full_`` the same once unpacked (equal when it is not
packed), ``blob`` its git id, by which it is fetched. Nothing in the list is looked at before the
signature is right. No files, no network.
"""

import json
import re
from dataclasses import dataclass

from . import __version__
from .app_version import is_newer
from .card_data_files import BY_NAME
from .models import DataError
from .signature import KEY_BYTES, is_signed

CONTENTS_NAME = "contents.signed"
SCHEMA = 1
MAX_BYTES = 200_000        # the list is about 2 KB
MAX_NUMBER = 10 ** 9       # versions and builds: plain counting numbers
MAX_NEWS, MAX_NEWS_LENGTH = 30, 300
SHA256, BLOB = re.compile(r"[0-9a-f]{64}"), re.compile(r"[0-9a-f]{40}")


class Refused(DataError):
    """This card data isn't used; the message says why. What is in use stays."""


class NeedsNewerApp(Refused):
    """Good card data, made for a newer version of the app."""


@dataclass(frozen=True)
class Entry:
    size: int
    sha256: str
    blob: str
    full_size: int
    full_sha256: str


@dataclass(frozen=True)
class Contents:
    version: int
    date: str
    game_build: int
    needs_app: str
    news: tuple
    files: dict      # published name -> Entry


DAMAGED = "The card data's contents list is damaged, so it was refused."


def _once(pairs):
    found = dict(pairs)
    if len(found) != len(pairs):   # two readers could each see another one
        raise ValueError("a name is there twice")
    return found


def _number(value, largest, smallest=1):
    if type(value) is not int or not smallest <= value <= largest:   # noqa: E721  (True is an int too)
        raise ValueError(f"not a fitting number: {value!r}")
    return value


def _text(value, pattern):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"not in the expected form: {value!r}")
    return value


def _entry(name, raw):
    largest = BY_NAME[name].largest
    entry = Entry(_number(raw["size"], largest), _text(raw["sha256"], SHA256), _text(raw["blob"], BLOB),
                  _number(raw["full_size"], largest), _text(raw["full_sha256"], SHA256))
    if not BY_NAME[name].packed and (entry.size, entry.sha256) != (entry.full_size, entry.full_sha256):
        raise ValueError(f"{name} isn't packed but has two sizes")
    return entry


def read_contents(data, keys=None, app=__version__):
    """The published file's bytes -> Contents. Refused, or NeedsNewerApp. The order matters: signature,
    then whether this app can understand it, then the rest (a newer app may know more files)."""
    line, newline, body = data[:MAX_BYTES + 1].partition(b"\n")
    if len(data) > MAX_BYTES or not newline or not re.fullmatch(rb"[0-9a-f]{%d}" % (2 * KEY_BYTES), line) \
            or not is_signed(body, bytes.fromhex(line.decode("ascii")), keys):
        raise Refused("The card data isn't signed by its owner, so it was refused.")
    try:
        raw = json.loads(body.decode("utf-8"), object_pairs_hook=_once)
        schema = _number(raw["schema"], MAX_NUMBER)
        needs = raw["needs_app"] if isinstance(raw["needs_app"], str) else ""
        too_new = is_newer(needs, app)
    except (ValueError, KeyError, TypeError, RecursionError):
        raise Refused(DAMAGED) from None
    if schema > SCHEMA or too_new:
        raise NeedsNewerApp(f"The new card data needs Autobattler Helper {needs} or newer (this is {app}).")
    try:
        if set(raw["files"]) != set(BY_NAME):
            raise ValueError("not the files a version holds")
        news = raw["news"]
        if not isinstance(news, list) or len(news) > MAX_NEWS or \
                any(not isinstance(n, str) or len(n) > MAX_NEWS_LENGTH for n in news):
            raise ValueError("news")
        return Contents(_number(raw["version"], MAX_NUMBER), _text(raw["date"], re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")),
                        _number(raw["game_build"], MAX_NUMBER), needs, tuple(news),
                        {name: _entry(name, entry) for name, entry in raw["files"].items()})
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Refused(DAMAGED) from None
