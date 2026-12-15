"""Which addresses the app may contact. No network: redirects are handed to the handler directly."""

import unittest
import urllib.request
from unittest import mock

from autobattle import card_art, card_file, compat, web

AT = "@"   # written apart, or the publish check takes these for email addresses
LOOKALIKES = (
    "http://github.com/x", "ftp://github.com/x", "//github.com/x", "", "file:///etc/hosts",
    "https://evilgithub.com/x", "https://github.com.evil.example/x", "https://sub.github.com/x",
    "https://evil.example/github.com", f"https://github.com{AT}evil.example/x", f"https://me{AT}github.com/x",
    f"https://me:pw{AT}github.com/x", f"https://github.com\\{AT}evil.example/x", "https://github.com:8443/x",
    "https://github.com:bad/x", "https://github.com./x", "https://github.com /x", "https://github.com/\r\nx",
    "https://gіthub.com/x", "https://evilgithubusercontent.com/x", "https://githubusercontent.com.evil.example/x")


class Addresses(unittest.TestCase):
    def test_only_githubs_exact_hosts_over_https(self):
        """Catches: a look-alike host, a hidden user@host form or another port being contacted,
        directly or through a redirect."""
        for url in LOOKALIKES:
            for redirected in (False, True):
                with self.subTest(url=url, redirected=redirected), self.assertRaises(web.UnsafeAddress):
                    web.check_address(url, redirected)
        for url in ("https://github.com/a/b", "https://api.github.com/repos/a/b", "https://GitHub.com:443/a"):
            web.check_address(url)

    def test_githubs_file_servers_count_only_after_a_redirect(self):
        """Catches: updates breaking because GitHub's own download servers are refused, or such a
        server (which holds anyone's files) being asked directly."""
        url = "https://objects.githubusercontent.com/some/file?sig=1"
        web.check_address(url, redirected=True)
        with self.assertRaises(web.UnsafeAddress):
            web.check_address(url)

    def test_a_redirect_is_checked_before_it_is_followed(self):
        """Catches: the first address being checked and the next one followed blindly."""
        handler, request = web.CheckedRedirects(), urllib.request.Request("https://github.com/a")
        with self.assertRaises(web.UnsafeAddress):
            handler.redirect_request(request, None, 302, "Found", {}, "https://evil.example/a")
        good = "https://release-assets.githubusercontent.com/a"
        self.assertEqual(handler.redirect_request(request, None, 302, "Found", {}, good).full_url, good)


class Certificates(unittest.TestCase):
    def test_every_download_uses_the_apps_certificates(self):
        """Catches: pictures missing in the installed Mac app: picture and card-file downloads used Python's
        own certificates (none in the packaged Mac app) while only the updater used the system's file."""
        context = compat.tls_context()
        seen = []

        def opened(request, timeout=None, context=None):
            seen.append(context)
            raise OSError("no network in tests")

        def handler_opened(self, request, timeout=None):   # the updater's opener: read its https handler's context
            seen.append(next(h._context for h in self.handlers if isinstance(h, urllib.request.HTTPSHandler)))
            raise OSError("no network in tests")
        with mock.patch("urllib.request.urlopen", opened), \
                mock.patch.object(urllib.request.OpenerDirector, "open", handler_opened), \
                mock.patch("autobattle.compat.ssl.create_default_context", return_value=context):
            for download in (lambda: card_art._fetch("https://example.invalid/a.png"),
                             lambda: card_file._fetch("https://example.invalid/cards.json"),
                             lambda: web.open_url("https://github.com/a", {}, 5)):
                with self.assertRaises(OSError):
                    download()
        self.assertEqual(seen, [context] * 3)

    def test_a_mac_uses_the_systems_certificate_file(self):
        """Catches: the Mac file being dropped, or asked for where it doesn't exist."""
        for mac, there, expected in ((True, True, compat.MAC_CA_FILE), (True, False, None), (False, True, None)):
            with self.subTest(mac=mac, there=there), mock.patch.object(compat, "IS_MAC", mac), \
                    mock.patch.object(compat.Path, "is_file", return_value=there), \
                    mock.patch.object(compat.ssl, "create_default_context") as made:
                compat.tls_context()
            made.assert_called_once_with(cafile=expected)


if __name__ == "__main__":
    unittest.main()
