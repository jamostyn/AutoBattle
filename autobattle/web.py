"""Talking to GitHub safely: the one place that decides which addresses the app may contact.

An address must be https on one of GitHub's own hosts, with no user name and no other port in it,
and every redirect is checked the same way before it is followed. No window, no app names; what
to ask and what to do with the answer is the caller's business (``release_update.py``).
"""

import ssl
import urllib.request
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from . import __version__
from .compat import IS_MAC

HOSTS = frozenset({"github.com", "api.github.com"})   # what the app asks: exact names, nothing that only ends alike
# GitHub answers a download with a redirect to a file server of its own. Their names change
# (objects., release-assets.), so any name UNDER this domain, which only GitHub can make, is fine there.
DOWNLOAD_DOMAIN = ".githubusercontent.com"
HTTPS_PORT = 443
TOKEN_HOST = "api.github.com"   # the only place a signed-in person's token is ever sent
MAC_CA_FILE = "/etc/ssl/cert.pem"  # Python on a Mac has no certificates of its own; the system has


class UnsafeAddress(Exception):
    """An address that isn't GitHub over https."""


def check_address(url, redirected=False):
    """UnsafeAddress unless ``url`` may be contacted. ``redirected``: GitHub itself sent the app there."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except ValueError:   # an impossible port or a broken address
        raise UnsafeAddress(url) from None
    odd = any(ord(c) <= 32 or ord(c) > 126 for c in url) or "\\" in url or "@" in parts.netloc
    known = host in HOSTS or (redirected and host.endswith(DOWNLOAD_DOMAIN))
    if parts.scheme != "https" or odd or not known or port not in (None, HTTPS_PORT):
        raise UnsafeAddress(url)


class CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_address(newurl, redirected=True)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect is an error (HTTPError 3xx): whatever the request carried goes nowhere else."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _context():
    return ssl.create_default_context(cafile=MAC_CA_FILE if IS_MAC and Path(MAC_CA_FILE).is_file() else None)


def prepare(url, headers, form=None):
    """(the request, the redirect rule) for an address. UnsafeAddress for a wrong place, or for a token
    (``Authorization``) that would go anywhere but to TOKEN_HOST. A request with a token or a form (which may
    hold one) never follows a redirect."""
    check_address(url)
    token = any(name.lower() == "authorization" for name in headers)
    if token and urlsplit(url).hostname != TOKEN_HOST:
        raise UnsafeAddress(url)
    request = urllib.request.Request(url, headers={"User-Agent": f"AutobattlerHelper/{__version__}", **headers},
                                     data=None if form is None else urlencode(form).encode("ascii"))
    return request, CheckedRedirects if form is None and not token else NoRedirects


def open_url(url, headers, timeout, form=None):
    """The open reply; ``form``: fields to send (a POST). UnsafeAddress before anything is sent to a wrong place;
    network errors as urllib raises them."""
    request, redirects = prepare(url, headers, form)
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_context()), redirects)
    return opener.open(request, timeout=timeout)
