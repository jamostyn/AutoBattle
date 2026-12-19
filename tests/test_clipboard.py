"""clipboard: the pure pieces (CF_HTML header, RTF escaping, osascript arguments,
Windows payloads, choice of writer) and the write flow with a stand-in widget, all
without a window. RealClipboardTest writes to the real clipboard and reads it back;
it runs only with WS_REAL_CLIPBOARD=1 on a Mac or Windows (a project's GitHub CI),
never in the agent sandbox."""
import gc
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from workspace_shared import clipboard as cb

HTML = '<table><tr><th>Name</th><td>Zoë ✓ 😀</td></tr></table>'


class FakeWidget:
    """Records Tk clipboard calls and runs `after` callbacks when asked."""

    def __init__(self):
        self.calls, self.pending = [], []

    def clipboard_clear(self):
        self.calls.append("clear")

    def clipboard_append(self, text):
        self.calls.append(("append", text))

    def after(self, ms, fn):
        self.pending.append(fn)

    def run_loop(self, done, seconds=5):
        end = time.monotonic() + seconds
        while not done and self.pending and time.monotonic() < end:
            self.pending.pop(0)()
            time.sleep(0.005)


class WriterForTest(unittest.TestCase):
    def test_systems(self):
        self.assertEqual(cb.writer_for("darwin"), "mac")
        self.assertEqual(cb.writer_for("win32"), "windows")
        self.assertEqual(cb.writer_for("linux"), "tk")


class CfHtmlTest(unittest.TestCase):
    def parts(self, data):
        head = data[:200].decode("ascii", errors="replace")
        return {k: cb.cf_offset(head, k)
                for k in ("StartHTML", "EndHTML", "StartFragment", "EndFragment")}

    def test_fragment_round_trip_counts_bytes(self):
        data = cb.cf_html_build(HTML)
        p = self.parts(data)
        self.assertEqual(data[p["StartFragment"]:p["EndFragment"]].decode("utf-8"), HTML)
        self.assertEqual(p["EndHTML"], len(data))
        page = cb.cf_html_document(data)
        self.assertTrue(page.startswith("<html><body><!--StartFragment-->"))
        self.assertTrue(page.endswith("<!--EndFragment--></body></html>"))
        self.assertIn(HTML, page)
        self.assertEqual(data[:p["StartHTML"]].decode("ascii").count("\r\n"), 5)

    def test_whole_page_keeps_its_own_body(self):
        page = '<html><head><meta charset="utf-8"></head><body class="x">' + HTML + "</body></html>"
        data = cb.cf_html_build(page)
        p = self.parts(data)
        self.assertEqual(data[p["StartFragment"]:p["EndFragment"]].decode("utf-8"), HTML)
        self.assertIn('<body class="x"><!--StartFragment-->', cb.cf_html_document(data))

    def test_trailing_nul_as_read_back(self):
        data = cb.cf_html_build(HTML) + b"\0"
        self.assertIn(HTML, cb.cf_html_document(data.rstrip(b"\0")))


class RtfAsciiTest(unittest.TestCase):
    def test_escapes(self):
        self.assertEqual(cb.rtf_ascii(r"{\rtf1 a\cell}"), r"{\rtf1 a\cell}")
        self.assertEqual(cb.rtf_ascii("é"), r"\u233?")
        self.assertEqual(cb.rtf_ascii("€"), r"\u8364?")
        self.assertEqual(cb.rtf_ascii("\uffe0"), r"\u-32?")
        self.assertEqual(cb.rtf_ascii("😀"), r"\u-10179?\u-8704?")   # two halves
        cb.rtf_ascii(HTML).encode("ascii")


class MacArgsTest(unittest.TestCase):
    def test_texts_are_arguments_never_script(self):
        nasty = "'); doShellScript('x'); //\"\\ -e"
        args = cb.mac_write_args(nasty + "\0end", html=nasty, rtf="é")
        self.assertEqual(args[:4], ["osascript", "-l", "JavaScript", "-e"])
        script = args[4]
        self.assertNotIn("doShellScript", script)
        self.assertEqual(args[5], "")                       # pasteboard first
        self.assertEqual(args[6:], [cb.MAC_HTML, nasty, cb.MAC_RTF, r"\u233?",
                                    cb.MAC_PLAIN, nasty + "end"])
        self.assertIn("clearContents", script)

    def test_plain_only_and_named_pasteboard(self):
        args = cb.mac_write_args("hi", pasteboard="ws-test")
        self.assertEqual(args[5:], ["ws-test", cb.MAC_PLAIN, "hi"])


class WinPayloadTest(unittest.TestCase):
    def test_payloads(self):
        out = dict(cb.win_payloads("a\tb", html=HTML, rtf="{\\rtf1 é}"))
        self.assertEqual(list(out), ["CF_UNICODETEXT", "HTML Format", "Rich Text Format"])
        self.assertEqual(out["CF_UNICODETEXT"], "a\tb\0".encode("utf-16-le"))
        self.assertTrue(out["HTML Format"].endswith(b"\0"))
        self.assertIn(HTML, cb.cf_html_document(out["HTML Format"].rstrip(b"\0")))
        self.assertEqual(out["Rich Text Format"], b"{\\rtf1 \\u233?}\0")
        self.assertEqual(list(dict(cb.win_payloads("x"))), ["CF_UNICODETEXT"])

    def test_null_owner_refused(self):
        self.assertFalse(cb._win_write(0, "x", None, None))


class WriteFlowTest(unittest.TestCase):
    def test_mac_runs_off_loop_and_never_touches_tk_clipboard(self):
        w, done, seen = FakeWidget(), [], []
        with mock.patch.object(cb, "writer_for", return_value="mac"), \
                mock.patch.object(cb, "_mac_write", side_effect=lambda a: seen.append(a) or True):
            cb.write(w, "plain", html=HTML, on_done=done.append)
            w.run_loop(done)
        self.assertEqual(done, [True])
        self.assertEqual(w.calls, [])
        self.assertEqual(seen[0][-2:], [cb.MAC_PLAIN, "plain"])

    def test_mac_failure_reports_false(self):
        w, done = FakeWidget(), []
        with mock.patch.object(cb, "writer_for", return_value="mac"), \
                mock.patch.object(cb, "_mac_write", side_effect=OSError("blocked")):
            cb.write(w, "plain", on_done=done.append)
            w.run_loop(done)
        self.assertEqual(done, [False])

    def test_other_systems_plain_through_tk(self):
        w, done = FakeWidget(), []
        with mock.patch.object(cb, "writer_for", return_value="tk"):
            cb.write(w, "plain", html=HTML, on_done=done.append)
        self.assertEqual(w.calls, ["clear", ("append", "plain")])
        self.assertEqual(done, [True])

    def test_read_failure_is_empty(self):
        class Broken:
            def clipboard_get(self, **kw):
                raise RuntimeError
        with mock.patch.object(cb, "writer_for", return_value="tk"):
            self.assertEqual(cb.read_html(Broken()), "")

    def test_no_window_toolkit_loaded(self):
        code = ("import sys, workspace_shared.clipboard; "
                "sys.exit('tkinter' in sys.modules)")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))
        self.assertEqual(subprocess.run([sys.executable, "-c", code], env=env).returncode, 0)


@unittest.skipUnless(os.environ.get("WS_REAL_CLIPBOARD") == "1"
                     and cb.writer_for() in ("mac", "windows"),
                     "real clipboard: only with WS_REAL_CLIPBOARD=1 on a Mac or Windows")
class RealClipboardTest(unittest.TestCase):
    def test_write_then_read(self):
        import tkinter as tk
        root = tk.Tk()
        # Cleanups run last-in first-out: destroy the window, then free it here on the main thread.
        # Left alone, a background thread started by a later test can end up freeing it, and Tcl
        # aborts the whole run ("async handler deleted by the wrong thread", exit 134 on a Mac).
        self.addCleanup(gc.collect)
        self.addCleanup(root.destroy)
        root.update()
        plain = "Name\tZoë\nAge\t12"
        done = []
        cb.write(root, plain, html=HTML, rtf="{\\rtf1\\ansi Name\\cell Zo\u00eb\\cell\\row}",
                 on_done=done.append)
        end = time.monotonic() + 10
        while not done and time.monotonic() < end:
            root.update()
            time.sleep(0.01)
        self.assertEqual(done, [True])
        self.assertIn(HTML, cb.read_html(root))
        self.assertEqual(root.clipboard_get().replace("\r\n", "\n"), plain)


if __name__ == "__main__":
    unittest.main()
