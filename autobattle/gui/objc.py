"""The one way into the Mac's Objective-C runtime (standard library ctypes), for window-level fixes
only Cocoa can make: the app's name (app_identity) and keeping the game in front while the overlay is
used (mac_focus). Nothing here runs off a Mac or inside the agent sandbox (`enabled`), where such a
call can crash Python; every caller treats a failure as "not available"."""

import ctypes
import ctypes.util
import os
import sys


def enabled():
    """True on a Mac outside the agent sandbox (where Objective-C calls must not run)."""
    return sys.platform == "darwin" and not os.environ.get("SANDBOX_RUNTIME")


class Runtime:
    """Sends Objective-C messages. `send(target, "selector:", *args, result=..., kinds=...)`: `kinds` are
    the ctypes types of the arguments (default: object pointers), `result` the type of the answer."""

    def __init__(self):
        self._lib = ctypes.CDLL(ctypes.util.find_library("objc"))
        self._lib.objc_getClass.restype = ctypes.c_void_p
        self._lib.objc_getClass.argtypes = [ctypes.c_char_p]
        self._lib.sel_registerName.restype = ctypes.c_void_p
        self._lib.sel_registerName.argtypes = [ctypes.c_char_p]
        self._send = ctypes.cast(self._lib.objc_msgSend, ctypes.c_void_p).value

    def cls(self, name):
        return self._lib.objc_getClass(name.encode())

    def send(self, target, selector, *args, result=ctypes.c_void_p, kinds=None):
        kinds = list(kinds) if kinds is not None else [ctypes.c_void_p] * len(args)
        function = ctypes.CFUNCTYPE(result, ctypes.c_void_p, ctypes.c_void_p, *kinds)(self._send)
        return function(target, self._lib.sel_registerName(selector.encode()), *args)

    def responds(self, target, selector):
        return bool(self.send(target, "respondsToSelector:", self._lib.sel_registerName(selector.encode()),
                              result=ctypes.c_bool))

    def string(self, text):
        """An NSString; returns (string, buffer): keep the buffer while the string is used."""
        raw = ctypes.create_string_buffer(text.encode())
        return self.send(self.cls("NSString"), "stringWithUTF8String:", ctypes.addressof(raw)), raw

    def text(self, string):
        """A Python str from an NSString ("" for none)."""
        if not string:
            return ""
        raw = self.send(string, "UTF8String", result=ctypes.c_char_p)
        return raw.decode("utf-8", "replace") if raw else ""
