"""Make a Tk program show its own name and icon instead of "Python".

Standard library only; reusable by any Tk project (copy this file).
Call `set_name()` BEFORE `tk.Tk()` and `set_icon(root)` right after.
Every step fails silently: a missing name or icon never stops the app.

macOS: the menu bar name comes from the program's bundle name, which for
`python3` is "Python". `set_name` replaces it in memory (CFBundleName in the
main bundle's info dictionary, and the process name) through the
Objective-C runtime, before Tk reads it. The Dock label under the icon is
set by the system from the .app on disk and is not changed by this.
The icon: Tk's `iconphoto(True, ...)` sets the application icon on macOS,
which the Dock and the pop-up dialogs both use.
Windows: an AppUserModelID groups the taskbar button under this app, not
under python.exe; `iconphoto` sets the window icon.
"""

import base64
import ctypes
import ctypes.util
import os
import struct
import sys
import tkinter as tk
import zlib

APP_NAME = "Autobattler Helper"
APP_ID = "AutobattlerHelper.App"
ICON_SIZE = 128


def _enabled():
    """True on a Mac outside the agent sandbox (where Objective-C calls must not run)."""
    return sys.platform == "darwin" and not os.environ.get("SANDBOX_RUNTIME")


def _objc_set_names(name):
    """macOS: set CFBundleName and the process name. Raises on any problem."""
    objc = ctypes.CDLL(ctypes.util.find_library("objc"))
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send = objc.objc_msgSend
    send.restype = ctypes.c_void_p

    def call(target, selector, *args):
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_void_p] * len(args)
        return send(target, objc.sel_registerName(selector.encode()), *args)

    # keep the byte buffer alive while the NSString is made from it
    def string_from(text):
        raw = ctypes.create_string_buffer(text.encode())
        return call(objc.objc_getClass(b"NSString"), "stringWithUTF8String:", ctypes.addressof(raw)), raw

    value, keep_alive = string_from(name)
    key, keep_alive_key = string_from("CFBundleName")
    bundle = call(objc.objc_getClass(b"NSBundle"), "mainBundle")
    info = call(bundle, "infoDictionary")
    call(info, "setObject:forKey:", value, key)
    process = call(objc.objc_getClass(b"NSProcessInfo"), "processInfo")
    call(process, "setProcessName:", value)
    return keep_alive, keep_alive_key


def set_name(name=APP_NAME):
    """Name the program (menu bar on macOS, taskbar group on Windows).
    Call before tk.Tk(). Returns True when a step ran without error."""
    try:
        if _enabled():
            _objc_set_names(name)
            return True
        if sys.platform == "win32":
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
            return True
    except Exception:  # noqa: BLE001 - cosmetic only, must never stop the app
        pass
    return False


def _chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def icon_png(size=ICON_SIZE):
    """A made-up app icon as PNG bytes: a blue rounded square with a gold
    crossed pair of bars and a dot (two sides facing off). No game art."""
    background, gold, edge = (38, 70, 130, 255), (240, 190, 60, 255), (20, 40, 80, 255)
    clear = (0, 0, 0, 0)
    radius, margin = size // 5, size // 16
    rows = []
    for y in range(size):
        row = bytearray([0])  # filter type: none
        for x in range(size):
            row += bytes(_pixel(x, y, size, radius, margin, background, gold, edge, clear))
        rows.append(bytes(row))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header)
            + _chunk(b"IDAT", zlib.compress(b"".join(rows))) + _chunk(b"IEND", b""))


def _inside_round_square(x, y, size, radius, margin):
    low, high = margin, size - 1 - margin
    if not (low <= x <= high and low <= y <= high):
        return False
    cx = min(max(x, low + radius), high - radius)
    cy = min(max(y, low + radius), high - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2


def _pixel(x, y, size, radius, margin, background, gold, edge, clear):
    if not _inside_round_square(x, y, size, radius, margin):
        return clear
    if not _inside_round_square(x, y, size, radius - 3, margin + 3):
        return edge
    third = size / 3
    on_diagonal = abs((x - size / 2) - (y - size / 2)) < size / 14 or abs((x - size / 2) + (y - size / 2)) < size / 14
    in_cross = third * 0.6 < x < size - third * 0.6 and third * 0.6 < y < size - third * 0.6
    centre = (x - size / 2) ** 2 + (y - size / 2) ** 2 < (size / 11) ** 2
    return gold if (on_diagonal and in_cross) or centre else background


def set_icon(root, title=None):
    """Set the window title (if given) and the application icon.
    Returns the PhotoImage (kept on the root so it is not garbage collected), or None."""
    try:
        if title:
            root.title(title)
        image = tk.PhotoImage(master=root, data=base64.b64encode(icon_png()))
        root.iconphoto(True, image)
        root._app_icon = image
        return image
    except Exception:  # noqa: BLE001 - cosmetic only
        return None
