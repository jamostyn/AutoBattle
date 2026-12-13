"""Card-data versions on this computer: putting a published one in place, and which one is used.

Each version is a whole folder of its own; it is used whole or not at all, and only while its signature
and every file's checksum are right (checked at every start). Which one is in use is one small file
(``STATE``) replaced in one step, so a crash, a full disk or a bad version leaves the old one in use.
The version before it is kept. Nothing outside this folder is ever written: the user's own minions and
warbands, imported card data and pictures are elsewhere.

    <folder>/12/cards/cards.json ...   a version's files where the app looks for them
    <folder>/12/contents.signed        its signed list
    <folder>/state.json                {"active": 12, "previous": 11, "highest": 12, "refused": {"13": "0.2.0"}}

Network: none; whoever fetched the files hands their bytes to ``install``. No window.
"""

import hashlib
import json
import os
import shutil
import tempfile
import time
import zlib
from pathlib import Path

from . import __version__, compat
from .card_data_contents import CONTENTS_NAME, MAX_NUMBER, NeedsNewerApp, Refused, read_contents
from .card_data_files import BY_NAME
from .models import DataError

STATE, LOCK = "state.json", "lock"
STAGING = "staging-"   # unfinished folders: cleaned up at the next install
KEYS = ("active", "previous", "highest", "refused")


def unpack(data, largest):
    """The contents of gzip ``data``. Refused when it is damaged, has anything after it, or would grow
    past ``largest`` bytes (it is never unpacked further than that)."""
    worker = zlib.decompressobj(wbits=31)   # 31: the gzip format
    try:
        full = worker.decompress(data, largest + 1)
    except zlib.error:
        raise Refused("A card data file is damaged, so the new card data was refused.") from None
    if len(full) > largest or not worker.eof or worker.unused_data:
        raise Refused("A card data file is not what it should be, so the new card data was refused.")
    return full


def _matches(data, size, sha256):
    return len(data) == size and hashlib.sha256(data).hexdigest() == sha256


def _write_down(path, data):
    """Write and make sure it is on the disk: a power cut after the switch must not leave a cut-short file."""
    with open(path, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _move(source, target):
    """os.replace, tried for two seconds on Windows, where a virus scanner may hold a new file for a moment."""
    for _ in range(20 if compat.IS_WIN else 0):
        try:
            return os.replace(source, target)
        except PermissionError:
            time.sleep(0.1)
    os.replace(source, target)


class Versions:
    """The versions in ``folder``. ``keys``: public keys (tests pass their own); ``app``: this app's version."""

    def __init__(self, folder, keys=None, app=__version__):
        self.folder, self.keys, self.app = Path(folder), keys, app

    # -- what is here ------------------------------------------------------------------------------
    def path(self, number):
        return self.folder / str(int(number))

    def _state(self):
        """The state file, or None when it is missing or not exactly what this file writes. OSError: it is there
        but can't be read now."""
        try:
            raw = json.loads((self.folder / STATE).read_text(encoding="utf-8"))
            numbers = [raw["highest"], *(raw[k] for k in ("active", "previous") if raw[k] is not None)]
            good = all(type(n) is int and 0 <= n <= MAX_NUMBER for n in numbers) and isinstance(raw["refused"], dict)
            return {k: raw[k] for k in KEYS} if good else None
        except (FileNotFoundError, ValueError, KeyError, TypeError, RecursionError):
            return None

    def _numbers(self):
        """Every version folder here, newest first."""
        try:
            names = [p.name for p in self.folder.iterdir() if p.is_dir()]
        except OSError:
            return []
        return sorted((int(n) for n in names if n.isascii() and n.isdigit() and str(int(n)) == n), reverse=True)

    def state(self):
        """The state; when its file is lost or damaged, worked out again from the good versions that are here."""
        state = self._state()
        if state is None:
            good = self._good({"refused": {}})
            highest = next((n for n in self._numbers() if self._signed(n)), 0)
            state = {"highest": highest, "refused": {}, **self._newest_two(good)}
        return state

    def _good(self, state):
        """Versions that can be used, newest first."""
        return [n for n in self._numbers() if not self._is_refused(state, n) and self.whole(n)]

    @staticmethod
    def _newest_two(good):
        return dict(zip(("active", "previous"), [*good[:2], None, None]))

    def _signed(self, number):
        """Whether this folder's list is rightly signed, also when it needs a newer app than this one."""
        try:
            return read_contents((self.path(number) / CONTENTS_NAME).read_bytes(), self.keys, self.app).version == number
        except NeedsNewerApp:
            return True
        except (OSError, DataError):
            return False

    def whole(self, number):
        """The version's Contents when its folder is complete, unchanged and fits this app; else None."""
        folder = self.path(number)
        try:
            contents = read_contents((folder / CONTENTS_NAME).read_bytes(), self.keys, self.app)
            if contents.version != number:
                return None
            for name, entry in contents.files.items():
                if not _matches((folder / BY_NAME[name].place).read_bytes(), entry.full_size, entry.full_sha256):
                    return None
        except (OSError, DataError):
            return None
        return contents

    def in_use(self):
        """(number, folder) of the version to use: the active one, else the one before it, else the newest other
        good one that was in use before; None when there is none."""
        try:
            state = self.state()
        except OSError:
            return None
        others = [n for n in self._numbers() if n <= state["highest"]]
        for number in dict.fromkeys([state["active"], state["previous"], *others]):
            if number is not None and not self._is_refused(state, number) and self.whole(number):
                return number, self.path(number)
        return None

    def _is_refused(self, state, number):
        """Refused by this version of the app (a newer app may be able to use it)."""
        return state["refused"].get(str(number)) == self.app

    def wanted(self, contents):
        """Is this published version news here? (Asked before anything is fetched.)"""
        try:
            state = self.state()
        except OSError:
            return False
        return self._is_news(state, contents.version) and not self._is_refused(state, contents.version)

    def _is_news(self, state, number):
        """Newer than all before it; or the active one again, when its files here are damaged."""
        return number > state["highest"] or (number == state["active"] and self.whole(number) is None)

    # -- changing ----------------------------------------------------------------------------------
    def _save(self, state):
        handle, name = tempfile.mkstemp(dir=self.folder, prefix=STAGING)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump(state, out)
                out.flush()
                os.fsync(out.fileno())
            _move(name, self.folder / STATE)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise

    def install(self, signed, files, problems):
        """Put one published version in place, used from the next start. -> its Contents.
        ``signed``: the contents list's bytes; ``files``: published name -> bytes; ``problems(folder)``:
        the trial load (card_data_check), [] when all is well. Refused / DataError: nothing has changed."""
        contents = read_contents(signed, self.keys, self.app)
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with compat.only_one(self.folder / LOCK):
                return self._install(contents, signed, files, problems)
        except BlockingIOError:
            raise DataError("Another open copy of Autobattler Helper is updating the card data. "
                            "Try again in a moment.") from None
        except OSError as err:
            raise DataError(f"The new card data couldn't be saved ({err}). The card data in use stays.") from err

    def _install(self, contents, signed, files, problems):
        state = self.state()
        number = contents.version
        if not self._is_news(state, number):
            raise Refused(f"Card data {number} is not newer than what was already used here "
                          f"({state['highest']}), so it was refused.")
        if self._is_refused(state, number):
            raise Refused(f"Card data {number} didn't work with this version of the app before.")
        used = self.in_use()   # kept as the one before: whatever really is in use until now
        before = used[0] if used else None
        for leftover in self.folder.glob(STAGING + "*"):
            try:
                shutil.rmtree(leftover) if leftover.is_dir() else leftover.unlink()
            except OSError:
                pass   # held by another program (Windows): the next install tries again
        staged = Path(tempfile.mkdtemp(dir=self.folder, prefix=STAGING))
        try:
            self._write(staged, contents, signed, files)
            found = problems(staged)
            if found:
                state["refused"] = {**state["refused"], str(number): self.app}
                self._save(state)
                raise Refused(f"Card data {number} didn't load, so it isn't used: {found[0]}")
            target = self.path(number)
            if target.exists():   # put there by an install that stopped before the switch
                shutil.rmtree(target)
            _move(staged, target)
            if self.whole(number) is None:
                raise DataError(f"Card data {number} wasn't saved whole. The card data in use stays.")
            # The one step that switches.
            self._save({**state, "active": number, "previous": before, "highest": max(number, state["highest"])})
        finally:
            shutil.rmtree(staged, ignore_errors=True)
        return contents

    def _write(self, folder, contents, signed, files):
        if set(files) != set(contents.files):
            raise Refused("The new card data isn't complete, so it was refused.")
        for name, entry in contents.files.items():
            data = files[name]
            if not _matches(data, entry.size, entry.sha256):
                raise Refused(f"{BY_NAME[name].words.capitalize()} doesn't match its checksum, "
                              "so the new card data was refused.")
            full = unpack(data, BY_NAME[name].largest) if BY_NAME[name].packed else data
            if not _matches(full, entry.full_size, entry.full_sha256):
                raise Refused(f"{BY_NAME[name].words.capitalize()} doesn't match its checksum, "
                              "so the new card data was refused.")
            target = folder / BY_NAME[name].place   # from the app's own list, never from the published one
            target.parent.mkdir(parents=True, exist_ok=True)
            _write_down(target, full)
        _write_down(folder / CONTENTS_NAME, signed)

    def loaded(self, number, worked):
        """Told at start, once the version in use was read. ``worked``: folders no longer needed go (all but it
        and the one before). Not worked: never tried again by this app; the one before is used from the next start."""
        try:
            with compat.only_one(self.folder / LOCK):
                state = self.state()
                if not worked:
                    state["refused"] = {**state["refused"], str(number): self.app}
                    self._save({**state, **self._newest_two([n for n in self._good(state) if n <= state["highest"]])})
                elif number == state["active"]:
                    for other in self._numbers():
                        if other not in (state["active"], state["previous"]):
                            shutil.rmtree(self.path(other), ignore_errors=True)
        except OSError:   # another copy is busy with it, or the disk: the next start does it
            pass
