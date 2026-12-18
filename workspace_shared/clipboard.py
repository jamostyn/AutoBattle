"""clipboard: put text on the system clipboard with formatted versions (HTML, RTF)
beside the plain one, and read the HTML version back. Standard library only.

    write(widget, plain, html=None, rtf=None, on_done=None)
    read_html(widget) -> str

`widget` is any Tk widget of the app. One way per system, chosen at run time:
- Mac: osascript (JavaScript) writes to the NSPasteboard: clear, then public.html,
  public.rtf and public.utf8-plain-text. The texts go in as program arguments, never
  into the script. It takes about 150 ms, so it runs on a worker thread and the Tk
  loop calls on_done(ok) when it is finished. Tk's own clipboard_append must never be
  called afterwards: it clears the formatted versions.
- Windows: the clipboard functions of user32 through ctypes, owned by the app's real
  window (a NULL owner makes SetClipboardData fail): CF_UNICODETEXT, "HTML Format"
  and "Rich Text Format". Done at once; on_done(ok) is called before write returns.
- Anything else: plain text through Tk.

tkinter is never imported here; the pure pieces (CF_HTML header, RTF escaping,
osascript arguments, choice of writer) are tested without a window.

Real clipboard tests (shared/python/tests/test_clipboard.py, RealClipboardTest) write
through `write` and read back through `read_html` and Tk. They are skipped unless the
environment variable WS_REAL_CLIPBOARD=1 is set, on a Mac or Windows with a screen.
A project that uses this part copies that test file next to its own tests (with the
part, like its other shared parts) and turns it on in its GitHub workflow, in the
macos-latest and windows-latest jobs only:

    - name: Real clipboard write-then-read
      env:
        WS_REAL_CLIPBOARD: "1"
      run: python -m unittest tests.test_clipboard -v

Never set it in the agent sandbox (osascript and windows are blocked there).
"""
from __future__ import annotations

import re
import subprocess
import sys
import threading
import time

TIMEOUT_S = 3          # one osascript / textutil run
POLL_MS = 30           # how often the Tk loop looks whether the Mac write is finished
OPEN_TRIES = 5         # another program may hold the Windows clipboard for a moment
OPEN_WAIT_S = 0.02

MAC_HTML, MAC_RTF, MAC_PLAIN = "public.html", "public.rtf", "public.utf8-plain-text"
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def writer_for(platform: str = sys.platform) -> str:
    """Which way this system writes and reads: 'mac', 'windows' or 'tk'."""
    if platform == "darwin":
        return "mac"
    if platform == "win32":
        return "windows"
    return "tk"


# -- pure pieces -------------------------------------------------------------------
_CF_HEADER = ("Version:0.9\r\nStartHTML:{:010d}\r\nEndHTML:{:010d}\r\n"
              "StartFragment:{:010d}\r\nEndFragment:{:010d}\r\n")
_START_MARK, _END_MARK = "<!--StartFragment-->", "<!--EndFragment-->"


def cf_html_build(html: str) -> bytes:
    """HTML -> Windows' 'HTML Format' clipboard data: a header giving UTF-8 byte
    positions of the page and of the fragment, then the page. A whole page keeps its
    own <html>/<body>; a fragment is wrapped in one."""
    body = re.search(r"<body[^>]*>(.*)</body>", html, re.S | re.I)
    if body:
        before, fragment, after = html[:body.start(1)], body[1], html[body.end(1):]
    else:
        before, fragment, after = "<html><body>", html, "</body></html>"
    before = (before + _START_MARK).encode("utf-8")
    fragment = fragment.encode("utf-8")
    after = (_END_MARK + after).encode("utf-8")
    start_html = len(_CF_HEADER.format(0, 0, 0, 0).encode("ascii"))
    start_fragment = start_html + len(before)
    end_fragment = start_fragment + len(fragment)
    end_html = end_fragment + len(after)
    header = _CF_HEADER.format(start_html, end_html, start_fragment, end_fragment)
    return header.encode("ascii") + before + fragment + after


def cf_html_document(data: bytes) -> str:
    """Windows' 'HTML Format' clipboard data -> the HTML page inside it. The data starts
    with a header such as 'StartHTML:0000000105' giving byte positions (not characters)."""
    head = data[:400].decode("ascii", errors="replace")
    start = cf_offset(head, "StartHTML")
    end = cf_offset(head, "EndHTML")
    if start is None or start < 0:
        start = cf_offset(head, "StartFragment") or 0
    if end is None or end <= start or end > len(data):
        end = len(data)
    return data[start:end].decode("utf-8", errors="replace")


def cf_offset(head: str, name: str) -> int | None:
    """The byte position called `name` in a CF_HTML header, or None."""
    m = re.search(name + r":(-?\d+)", head)
    return int(m[1]) if m else None


def rtf_ascii(rtf: str) -> str:
    r"""RTF with every non-ASCII character written as \uN? (signed 16-bit; two for
    characters beyond U+FFFF), so it is valid as plain ASCII on every system."""
    out = []
    for ch in rtf:
        code = ord(ch)
        if code < 128:
            out.append(ch)
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            unit = int.from_bytes(units[i:i + 2], "little")
            out.append("\\u%d?" % (unit - 0x10000 if unit > 0x7FFF else unit))
    return "".join(out)


def _arg(text: str) -> str:
    return text.replace("\0", "")   # a program argument can't hold a NUL


# JavaScript for Automation, run by osascript. argv[0] names the pasteboard ('' = the
# normal clipboard; tests use their own), then pairs of type and text.
_MAC_WRITE = """
ObjC.import('AppKit');
function run(argv) {
  var pb = argv[0] ? $.NSPasteboard.pasteboardWithName($(argv[0]))
                   : $.NSPasteboard.generalPasteboard;
  pb.clearContents;
  var ok = true;
  for (var i = 1; i + 1 < argv.length; i += 2) {
    if (!pb.setStringForType($(argv[i + 1]), $(argv[i]))) ok = false;
  }
  return ok ? 'ok' : 'failed';
}
"""


def mac_write_args(plain: str, html: str | None = None, rtf: str | None = None,
                   pasteboard: str = "") -> list[str]:
    """The osascript command that writes these versions; texts are arguments only.
    The pasteboard name comes first, so no text is ever read as an osascript option."""
    pairs = []
    if html is not None:
        pairs += [MAC_HTML, _arg(html)]
    if rtf is not None:
        pairs += [MAC_RTF, _arg(rtf_ascii(rtf))]
    pairs += [MAC_PLAIN, _arg(plain)]
    return ["osascript", "-l", "JavaScript", "-e", _MAC_WRITE, pasteboard, *pairs]


# -- Mac -----------------------------------------------------------------------------
# Read HTML (or RTF) from a pasteboard. argv[0] as in _MAC_WRITE.
_MAC_READ = """
ObjC.import('AppKit');
function run(argv) {
  var pb = argv[0] ? $.NSPasteboard.pasteboardWithName($(argv[0]))
                   : $.NSPasteboard.generalPasteboard;
  var h = pb.stringForType($('public.html'));
  if (!h.isNil()) return 'html:' + ObjC.unwrap(h);
  var r = pb.stringForType($('public.rtf'));
  if (!r.isNil()) return 'rtf:' + ObjC.unwrap(r);
  return '';
}
"""


def _mac_write(args: list[str]) -> bool:
    out = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT_S)
    return out.returncode == 0 and out.stdout.strip() == "ok"


def _mac_read_html(pasteboard: str = "") -> str:
    out = subprocess.run(["osascript", "-l", "JavaScript", "-e", _MAC_READ, pasteboard],
                         capture_output=True, text=True, timeout=TIMEOUT_S).stdout
    out = out.rstrip("\n")
    if out.startswith("html:"):
        return out[5:]
    if out.startswith("rtf:"):
        return subprocess.run(["textutil", "-stdin", "-format", "rtf", "-convert", "html",
                               "-stdout"], input=out[4:], capture_output=True, text=True,
                              timeout=TIMEOUT_S).stdout
    return ""


def _off_loop(widget, work, on_done) -> None:
    """Run work() on a worker thread; the Tk loop calls on_done(result) when it ends.
    Only the Tk loop touches Tk; a failure in work() counts as False."""
    box: list[bool] = []

    def run():
        try:
            box.append(bool(work()))
        except Exception:
            box.append(False)

    def check():
        if not box:
            try:
                widget.after(POLL_MS, check)
            except Exception:
                pass            # the window is gone: nobody is left to tell
            return
        if on_done is not None:
            on_done(box[0])

    threading.Thread(target=run, daemon=True).start()
    widget.after(POLL_MS, check)


# -- Windows -------------------------------------------------------------------------
_win = None


def _win_api():
    """user32 and kernel32 with 64-bit-safe argument and result types. Own WinDLL
    objects, so the app's other ctypes code can't change these types."""
    global _win
    if _win is None:
        import ctypes
        from ctypes import wintypes as w
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        for fn, args, res in (
                (user32.OpenClipboard, [w.HWND], w.BOOL),
                (user32.CloseClipboard, [], w.BOOL),
                (user32.EmptyClipboard, [], w.BOOL),
                (user32.GetClipboardData, [w.UINT], w.HANDLE),
                (user32.SetClipboardData, [w.UINT, w.HANDLE], w.HANDLE),
                (user32.RegisterClipboardFormatW, [w.LPCWSTR], w.UINT),
                (kernel32.GlobalAlloc, [w.UINT, ctypes.c_size_t], w.HGLOBAL),
                (kernel32.GlobalFree, [w.HGLOBAL], w.HGLOBAL),
                (kernel32.GlobalLock, [w.HGLOBAL], ctypes.c_void_p),
                (kernel32.GlobalUnlock, [w.HGLOBAL], w.BOOL),
                (kernel32.GlobalSize, [w.HGLOBAL], ctypes.c_size_t)):
            fn.argtypes, fn.restype = args, res
        _win = (ctypes, user32, kernel32)
    return _win


def _win_open(user32, hwnd) -> bool:
    for _ in range(OPEN_TRIES):
        if user32.OpenClipboard(hwnd):
            return True
        time.sleep(OPEN_WAIT_S)
    return False


def window_handle(widget) -> int:
    """The real Windows handle of the widget's top-level window (its outer frame)."""
    return int(widget.winfo_toplevel().wm_frame(), 16)


def _win_put(ctypes, user32, kernel32, fmt: int, data: bytes) -> bool:
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        return False
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        return False
    ctypes.memmove(pointer, data, len(data))
    kernel32.GlobalUnlock(handle)
    if not user32.SetClipboardData(fmt, handle):
        kernel32.GlobalFree(handle)     # still ours: the system took nothing
        return False
    return True                         # the system owns the memory now


def win_payloads(plain: str, html: str | None = None,
                 rtf: str | None = None) -> list[tuple[str, bytes]]:
    """(format name, bytes) for each version, each ending in its NUL. Plain text is
    first; 'CF_UNICODETEXT' stands for the built-in number 13."""
    out = [("CF_UNICODETEXT", (plain + "\0").encode("utf-16-le"))]
    if html is not None:
        out.append(("HTML Format", cf_html_build(html) + b"\0"))
    if rtf is not None:
        out.append(("Rich Text Format", rtf_ascii(rtf).encode("ascii") + b"\0"))
    return out


def _win_write(hwnd: int, plain: str, html: str | None, rtf: str | None) -> bool:
    if not hwnd:
        return False        # a NULL owner makes SetClipboardData fail later
    ctypes, user32, kernel32 = _win_api()
    if not _win_open(user32, hwnd):
        return False
    try:
        if not user32.EmptyClipboard():
            return False
        ok = True
        for name, data in win_payloads(plain, html, rtf):
            fmt = CF_UNICODETEXT if name == "CF_UNICODETEXT" else \
                user32.RegisterClipboardFormatW(name)
            ok = bool(fmt) and _win_put(ctypes, user32, kernel32, fmt, data) and ok
        return ok
    finally:
        user32.CloseClipboard()


def _win_read_html() -> str:
    ctypes, user32, kernel32 = _win_api()
    fmt = user32.RegisterClipboardFormatW("HTML Format")
    if not _win_open(user32, None):     # reading needs no owner
        return ""
    try:
        handle = user32.GetClipboardData(fmt)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            data = ctypes.string_at(pointer, kernel32.GlobalSize(handle))
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()
    return cf_html_document(data.rstrip(b"\0"))


# -- public ----------------------------------------------------------------------------
def write(widget, plain: str, html: str | None = None, rtf: str | None = None,
          on_done=None) -> None:
    """Put `plain`, and the HTML and RTF versions given, on the clipboard.
    on_done(ok) is called from the Tk loop when finished (on a Mac, about 150 ms later;
    elsewhere before this returns). ok is False if the clipboard could not be written."""
    way = writer_for()
    if way == "mac":
        args = mac_write_args(plain, html, rtf)
        _off_loop(widget, lambda: _mac_write(args), on_done)
        return
    try:
        if way == "windows":
            ok = _win_write(window_handle(widget), plain, html, rtf)
        else:
            widget.clipboard_clear()
            widget.clipboard_append(plain)
            ok = True
    except Exception:
        ok = False
    if on_done is not None:
        on_done(ok)


def read_html(widget) -> str:
    """The clipboard's formatted (HTML) version, or '' if it has none or can't be read."""
    try:
        way = writer_for()
        if way == "mac":
            return _mac_read_html()
        if way == "windows":
            return _win_read_html()
        return widget.clipboard_get(type="text/html")
    except Exception:   # any failure here just means: paste the plain text instead
        return ""
