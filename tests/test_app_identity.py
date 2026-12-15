"""app_identity: the parts that need no window (PNG icon data, guards that keep
the Objective-C call off non-Macs and out of the agent sandbox) plus one hidden-window test."""

import base64
import struct
import unittest
import zlib
from unittest import mock

from autobattle.gui import app_identity
from tests.helpers import hidden_root


class IconData(unittest.TestCase):
    def test_png_is_valid(self):
        data = app_identity.icon_png()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        pos, kinds, idat = 8, [], b""
        while pos < len(data):
            (length,) = struct.unpack(">I", data[pos:pos + 4])
            kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
            (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
            self.assertEqual(crc, zlib.crc32(kind + body) & 0xFFFFFFFF)
            kinds.append(kind)
            if kind == b"IDAT":
                idat += body
            if kind == b"IHDR":
                self.assertEqual(struct.unpack(">II", body[:8]), (app_identity.ICON_SIZE,) * 2)
            pos += 12 + length
        self.assertEqual(kinds, [b"IHDR", b"IDAT", b"IEND"])
        size = app_identity.ICON_SIZE
        self.assertEqual(len(zlib.decompress(idat)), size * (size * 4 + 1))

    def test_icon_has_clear_corner_and_colour(self):
        size = app_identity.ICON_SIZE
        raw = zlib.decompress(b"".join(
            data for kind, data in _chunks(app_identity.icon_png()) if kind == b"IDAT"))
        row = lambda y: raw[y * (size * 4 + 1) + 1:(y + 1) * (size * 4 + 1)]
        self.assertEqual(row(0)[3], 0)  # corner transparent
        self.assertEqual(row(size // 2)[size * 2 + 3], 255)  # centre opaque


def _chunks(data):
    pos = 8
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        yield data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        pos += 12 + length


class Guards(unittest.TestCase):
    def test_no_objective_c_off_mac_or_in_sandbox(self):
        with mock.patch.object(app_identity, "_objc_set_names") as call:
            with mock.patch.object(app_identity.sys, "platform", "linux"):
                self.assertFalse(app_identity.set_name())
            with mock.patch.object(app_identity.sys, "platform", "darwin"), \
                    mock.patch.dict(app_identity.os.environ, {"SANDBOX_RUNTIME": "1"}):
                self.assertFalse(app_identity.set_name())
            call.assert_not_called()

    def test_mac_call_happens_and_failure_is_silent(self):
        with mock.patch.object(app_identity.sys, "platform", "darwin"), \
                mock.patch.dict(app_identity.os.environ, {}, clear=False) as env:
            env.pop("SANDBOX_RUNTIME", None)
            with mock.patch.object(app_identity, "_objc_set_names") as call:
                self.assertTrue(app_identity.set_name("X"))
                call.assert_called_once_with("X")
            with mock.patch.object(app_identity, "_objc_set_names", side_effect=OSError):
                self.assertFalse(app_identity.set_name())


class Window(unittest.TestCase):
    def test_title_and_icon_set(self):
        root = hidden_root()
        image = app_identity.set_icon(root, "Autobattler Helper")
        self.assertEqual(root.title(), "Autobattler Helper")
        self.assertIsNotNone(image)
        self.assertEqual(image.width(), app_identity.ICON_SIZE)


if __name__ == "__main__":
    unittest.main()
