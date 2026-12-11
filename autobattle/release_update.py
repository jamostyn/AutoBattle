"""Finding and fetching a newer release of the packaged app.

Releases are published on the public GitHub repository; the app asks GitHub's public API for the
newest one (no sign-in). This file only finds, downloads and checks: putting the download in
place of the running app is ``release_install.py``. Network access is passed in as functions so
tests can use made-up release data.
"""

from __future__ import annotations

import hashlib
import json
import re
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import shutil

from . import __version__, compat, release_install
from .compat import IS_MAC, IS_WIN
from .paths import state_path
from .updates import UpdateError

REPO = "jamostyn/AutoBattle"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
# The files a release carries, per system. The build scripts and release.yml use the same names
# (tests/test_release_update.py checks they agree). Each also has "<name>.sha256".
MAC_ASSET = "AutobattlerHelper-mac-arm64.zip"
WINDOWS_ASSET = "AutobattlerHelper-windows-x64.exe"
CHECKSUM_SUFFIX = ".sha256"
CHECK_EVERY_S = 24 * 3600     # the automatic check at start-up runs at most once a day
TIMEOUT_S = 20                # a slow connection gets this long per request
MAX_BYTES = 400 * 1024 * 1024  # larger than any real build; refuses a runaway download
MAX_NEWS_LINES = 30
TRUSTED_HOSTS = ("github.com", "githubusercontent.com")
MAC_CA_FILE = "/etc/ssl/cert.pem"  # Python on a Mac has no certificates of its own; the system has
NO_NETWORK = "Couldn't reach the update server. Check your internet connection and try again."


@dataclass(frozen=True)
class Release:
    version: str
    news: list[str]
    asset_name: str
    asset_url: str
    asset_size: int
    checksum_url: str


# -- versions ---------------------------------------------------------------------------------
def parse_version(text: str) -> tuple[int, int, int]:
    """'v1.2.3' or '1.2.3' -> (1, 2, 3). Anything else (a beta tag, say) is refused."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(text).strip())
    if not found:
        raise ValueError(f"not a version number: {text!r}")
    return tuple(int(part) for part in found.groups())  # type: ignore[return-value]


def is_newer(candidate: str, current: str = __version__) -> bool:
    return parse_version(candidate) > parse_version(current)


# -- which file ---------------------------------------------------------------------------------
def asset_name(is_mac: bool = IS_MAC, is_win: bool = IS_WIN, machine: str | None = None) -> str:
    """The release file for this computer, or UpdateError when there is none."""
    if is_win:
        return WINDOWS_ASSET   # also runs on Windows on ARM
    if is_mac:
        import platform
        if (machine or platform.machine()) == "arm64":
            return MAC_ASSET
        raise UpdateError("The packaged app is only built for Macs with an Apple chip, "
                          "so this Mac can't update itself.")
    raise UpdateError("Self-updating is only available on Windows and on Macs with an Apple chip.")


def release_from_api(data: dict, wanted: str) -> Release:
    """Read GitHub's answer for one release. UpdateError when it lacks what the app needs."""
    try:
        version = ".".join(map(str, parse_version(data["tag_name"])))
        assets = {a["name"]: a for a in data["assets"]}
        asset = assets[wanted]
        checksum = assets[wanted + CHECKSUM_SUFFIX]
        news = _news(data.get("body") or "")
        return Release(version, news, wanted, asset["browser_download_url"], int(asset["size"]),
                       checksum["browser_download_url"])
    except (KeyError, TypeError, ValueError):
        raise UpdateError("The newest release on GitHub is missing a file this computer needs, "
                          "so it can't be installed from here.") from None


def _news(body: str) -> list[str]:
    """Release notes as plain lines: markdown bullets and headings lose their marks."""
    lines = (re.sub(r"^\s*(?:[-*+]\s+|#+\s*)", "", line).strip() for line in body.splitlines())
    return [line for line in lines if line][:MAX_NEWS_LINES] or ["Small changes"]


# -- talking to GitHub ----------------------------------------------------------------------------
def _context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=MAC_CA_FILE if IS_MAC and Path(MAC_CA_FILE).is_file()
                                      else None)


def _open(url: str):
    if urlparse(url).scheme != "https" or not any(
            (urlparse(url).hostname or "").endswith(host) for host in TRUSTED_HOSTS):
        raise UpdateError("The update points somewhere that isn't GitHub, so it was refused.")
    request = urllib.request.Request(url, headers={
        "User-Agent": f"AutobattlerHelper/{__version__}", "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(request, timeout=TIMEOUT_S, context=_context())


def get_json(url: str) -> dict | None:
    """GitHub's answer as data; None when it says there is nothing there (no release yet)."""
    try:
        with _open(url) as reply:
            return json.loads(reply.read(MAX_BYTES))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise UpdateError(NO_NETWORK) from None
    except (OSError, ValueError):   # no network, a timeout, a bad certificate, a broken answer
        raise UpdateError(NO_NETWORK) from None


def get_text(url: str) -> str:
    try:
        with _open(url) as reply:
            return reply.read(MAX_BYTES).decode("utf-8", "replace")
    except (OSError, ValueError):
        raise UpdateError(NO_NETWORK) from None


def latest(wanted: str | None = None, fetch=get_json) -> Release | None:
    """The newest published release (any version), or None when nothing is published yet."""
    data = fetch(API_LATEST)
    return None if data is None else release_from_api(data, wanted or asset_name())


def newer_release(current: str = __version__, wanted: str | None = None,
                  fetch=get_json) -> Release | None:
    release = latest(wanted, fetch)
    return release if release and is_newer(release.version, current) else None


# -- download and check -----------------------------------------------------------------------------
def parse_checksum(text: str) -> str:
    """The SHA-256 in a '<hash>  <file name>' line (or a bare hash)."""
    words = text.split()
    if not words or not re.fullmatch(r"[0-9a-fA-F]{64}", words[0]):
        raise UpdateError("The checksum published with the update is unreadable, so the "
                          "update was refused.")
    return words[0].lower()


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def verify(path: Path, size: int, sha256: str) -> None:
    """Delete the file and raise unless it has exactly the published size and SHA-256."""
    if path.stat().st_size != size or sha256_of(path) != sha256:
        path.unlink(missing_ok=True)
        raise UpdateError("The downloaded update doesn't match its published checksum, so it "
                          "was thrown away. Try again later.")


def download(release: Release, folder: Path, get=None, opener=None) -> Path:
    """Fetch the release file into ``folder`` and verify it. -> the file's path."""
    get, opener = get or get_text, opener or _open
    expected = parse_checksum(get(release.checksum_url))
    if not 0 < release.asset_size <= MAX_BYTES:
        raise UpdateError("The update has an unexpected size, so it was refused.")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / release.asset_name
    try:
        with opener(release.asset_url) as reply, open(target, "wb") as out:
            received = 0
            for block in iter(lambda: reply.read(1 << 20), b""):
                received += len(block)
                if received > release.asset_size:
                    break   # more than published: verify() below fails it
                out.write(block)
    except (OSError, ValueError):
        target.unlink(missing_ok=True)
        raise UpdateError(NO_NETWORK) from None
    verify(target, release.asset_size, expected)
    return target


# -- once a day ---------------------------------------------------------------------------------
def _stamp_file() -> Path:
    return state_path("update_check.json")


def check_is_due(now: float | None = None, stamp: Path | None = None) -> bool:
    """False when the automatic check already ran within the last day."""
    try:
        last = float(json.loads((stamp or _stamp_file()).read_text(encoding="utf-8"))["last"])
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return (time.time() if now is None else now) - last >= CHECK_EVERY_S or last > time.time() + 60


def record_check(now: float | None = None, stamp: Path | None = None) -> None:
    try:
        (stamp or _stamp_file()).write_text(
            json.dumps({"last": time.time() if now is None else now}), encoding="utf-8")
    except OSError:
        pass  # worst case the next start checks again


# -- the packaged-app updater, as the Check for updates button uses it ------------------------------
# Same four functions as the development-copy updater in updates.py (see updates.current()).
AUTOMATIC = True   # the button may also check by itself at start-up, when due()
_found: Release | None = None


def due() -> bool:
    return check_is_due()


def check(fetch=get_json) -> list[str]:
    """Ask GitHub. -> what's new, one line each ([] = already the newest)."""
    global _found
    _found = newer_release(fetch=fetch)
    record_check()   # only reached when GitHub answered
    return [f"Version {_found.version}", *_found.news] if _found else []


def apply() -> None:
    """Download, verify and test the release check() found, and start the helper that swaps it
    in once this app quits. UpdateError when anything goes wrong; nothing is changed then."""
    release, target = _found, compat.app_location()
    if release is None or target is None:
        raise UpdateError("There is no update to install. Check for updates first.")
    release_install.check_can_replace(target)
    folder = release_install.staging_folder()
    shutil.rmtree(folder, ignore_errors=True)
    staged = release_install.stage(download(release, folder / "download"), folder / "new")
    reason = release_install.self_test(staged)
    if reason:
        raise UpdateError("The new version doesn't work on this computer, so nothing was "
                          f"changed.\n\n{reason}")
    release_install.start_helper(staged, target, state_path("update_note.json"),
                                 release.news, release.version)


def start_again() -> None:
    """Nothing to do: the helper starts the app again once it has been replaced."""


def describe() -> str:
    return "Standalone app"


def take_note() -> str | None:
    """What happened to the last update, once."""
    release_install.clean_staging()
    return release_install.take_note(running=__version__)
