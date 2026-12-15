"""One secret kept in the system's own store: the Keychain on a Mac, the Credential Manager on Windows.

It is never written to a file, never given to another program as an argument (other programs can read those),
and never put in a message. Elsewhere there is no store and the caller keeps the secret in memory only.
``load`` tells "nothing is kept" (None) from "can't be read now" (OSError: a locked Keychain, say).
"""

import base64
import binascii
import subprocess

from . import compat

SERVICE = "Autobattler Helper card data"   # the entry's name in the system's list of passwords
ACCOUNT = "github"
SECURITY = "/usr/bin/security"
TIME_LIMIT_S = 60    # the Mac may ask the person to unlock the Keychain
NOT_FOUND = 44       # security's exit code when there is no such entry


class NoStore:
    """For systems without one: nothing is kept after the app closes."""

    def load(self):
        return None

    def save(self, secret):
        return False

    def delete(self):
        pass


class MacStore:
    def __init__(self, service=SERVICE):
        self.service = service

    def _ask(self, *args, told=None):
        try:
            return subprocess.run([SECURITY, *args], input=told, capture_output=True, text=True, timeout=TIME_LIMIT_S)
        except subprocess.TimeoutExpired:   # an OSError like the others; its own text could hold output
            raise OSError("the Keychain didn't answer") from None

    def load(self):
        done = self._ask("find-generic-password", "-s", self.service, "-a", ACCOUNT, "-w")
        if done.returncode == NOT_FOUND:
            return None
        if done.returncode:
            raise OSError(f"the Keychain couldn't be read (code {done.returncode})")
        return _from_plain(done.stdout.strip())

    def save(self, secret):
        """-> whether it is kept now. The command goes in through standard input, where no other program sees it."""
        self._ask("-i", told=f'add-generic-password -U -s "{self.service}" -a "{ACCOUNT}" -w "{_plain(secret)}"\n')
        return self.load() == secret

    def delete(self):
        done = self._ask("delete-generic-password", "-s", self.service, "-a", ACCOUNT)
        if done.returncode not in (0, NOT_FOUND):
            raise OSError(f"the Keychain entry couldn't be removed (code {done.returncode})")


class WindowsStore:
    GENERIC, THIS_COMPUTER = 1, 2      # kinds of entry, and how long it lasts (wincred.h)
    MISSING = 1168                     # ERROR_NOT_FOUND
    LARGEST = 5 * 512                  # bytes an entry holds

    def __init__(self, service=SERVICE):
        import ctypes
        from ctypes import wintypes as w

        class Entry(ctypes.Structure):
            _fields_ = [("flags", w.DWORD), ("kind", w.DWORD), ("name", w.LPWSTR), ("comment", w.LPWSTR),
                        ("written", w.FILETIME), ("size", w.DWORD), ("blob", ctypes.POINTER(ctypes.c_ubyte)),
                        ("persist", w.DWORD), ("attribute_count", w.DWORD), ("attributes", ctypes.c_void_p),
                        ("alias", w.LPWSTR), ("user", w.LPWSTR)]
        self.service, self.ctypes, self.Entry = service, ctypes, Entry
        dll = self.dll = ctypes.WinDLL("advapi32", use_last_error=True)
        dll.CredWriteW.argtypes = [ctypes.POINTER(Entry), w.DWORD]
        dll.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.POINTER(Entry))]
        dll.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
        dll.CredFree.argtypes, dll.CredFree.restype = [ctypes.c_void_p], None
        for call in (dll.CredWriteW, dll.CredReadW, dll.CredDeleteW):
            call.restype = w.BOOL

    def load(self):
        found = self.ctypes.POINTER(self.Entry)()
        if not self.dll.CredReadW(self.service, self.GENERIC, 0, self.ctypes.byref(found)):
            code = self.ctypes.get_last_error()
            if code == self.MISSING:
                return None
            raise OSError(f"the Credential Manager couldn't be read (code {code})")
        try:
            return _from_plain(self.ctypes.string_at(found.contents.blob, found.contents.size).decode("ascii", "replace"))
        finally:
            self.dll.CredFree(found)

    def save(self, secret):
        data = _plain(secret).encode("ascii")
        if len(data) > self.LARGEST:
            return False
        blob = (self.ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        entry = self.Entry(kind=self.GENERIC, name=self.service, size=len(data), persist=self.THIS_COMPUTER, user=ACCOUNT,
                           blob=self.ctypes.cast(blob, self.ctypes.POINTER(self.ctypes.c_ubyte)))
        return bool(self.dll.CredWriteW(self.ctypes.byref(entry), 0)) and self.load() == secret

    def delete(self):
        if not self.dll.CredDeleteW(self.service, self.GENERIC, 0):
            code = self.ctypes.get_last_error()
            if code != self.MISSING:
                raise OSError(f"the Credential Manager entry couldn't be removed (code {code})")


def _plain(secret):
    """The secret in letters, digits, - and _ only, so no store or command line reads anything into it."""
    return base64.urlsafe_b64encode(secret.encode("utf-8")).decode("ascii").rstrip("=")


def _from_plain(text):
    """The secret again; None when the entry holds something this app didn't write."""
    try:
        return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True).decode("utf-8")
    except (binascii.Error, ValueError):
        return None


def for_this_computer():
    return MacStore() if compat.IS_MAC else WindowsStore() if compat.IS_WIN else NoStore()
