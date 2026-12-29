"""Putting a downloaded version in place of the running packaged app, safely.

The running app cannot replace itself, so the work is done by a helper: the NEW version's own
program, started with ``--apply-update`` just before the old app quits. The helper waits for the
old app to close, moves the old app aside as a backup, copies the new one in, runs the new one's
``--self-test``, and puts the backup back if that fails. Either way it starts the app again and
leaves a short note that the next start shows. Nothing here touches the data folder.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from . import compat
from .paths import state_path
from .updates import UpdateError

BACKUP_SUFFIX = ".previous"
SELF_TEST_TIMEOUT_S = 180   # a one-file Windows app unpacks itself first
QUIT_TIMEOUT_S = 60         # how long the helper waits for the old app to close


# -- before quitting: unpack and test the new copy ------------------------------------------------
def staging_folder() -> Path:
    return state_path("update-staging")


def check_can_replace(target: Path) -> None:
    """UpdateError, with what to do about it, when the app can't be swapped where it is."""
    if "AppTranslocation" in str(target):   # a Mac runs a just-downloaded app from a read-only copy
        raise UpdateError("Drag Autobattler Helper from Downloads into Applications, open it "
                          "from there, then try again.")
    if not os.access(target.parent, os.W_OK):
        raise UpdateError("Autobattler Helper is in a place this account can't change "
                          f"({target.parent}). Move it to Applications (Mac) or a folder you "
                          "own (Windows), open it from there, then try again.")


def stage(download: Path, folder: Path) -> Path:
    """Unpack the downloaded file into an empty ``folder``. -> the new app, ready to test."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    if download.suffix == ".zip":
        try:
            compat.unzip_app(download, folder)
        except (OSError, subprocess.CalledProcessError, ValueError) as exc:  # zipfile: BadZipFile
            raise UpdateError(f"The downloaded update couldn't be unpacked ({exc}).") from None
        apps = [p for p in folder.iterdir() if p.suffix == ".app"]
        if len(apps) != 1:
            raise UpdateError("The downloaded update isn't a single app, so it was refused.")
        return apps[0]
    staged = folder / download.name
    shutil.move(str(download), staged)
    staged.chmod(0o755)
    return staged


def self_test(app: Path) -> str | None:
    """Run the app's own headless check. -> None when it passes, else a short reason."""
    program = compat.app_executable(app)
    try:
        done = subprocess.run([str(program), "--self-test"], capture_output=True, text=True,
                              errors="replace", timeout=SELF_TEST_TIMEOUT_S,
                              stdin=subprocess.DEVNULL, **compat.NO_CONSOLE)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"it didn't start ({exc})"
    if done.returncode:
        return (done.stderr or done.stdout or f"it stopped with code {done.returncode}").strip()[-300:]
    return None


# -- the swap --------------------------------------------------------------------------------------
class NotPutBack(Exception):
    """The new version failed and the old one could not be put back; it is still whole at ``backup``."""

    def __init__(self, backup: Path, reason: str):
        super().__init__(reason)
        self.backup = backup


def copy_app(source: Path, target: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target)


def remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def put_back(backup: Path, target: Path) -> bool:
    """Put the old app where it was. -> False when neither moving nor copying it works."""
    try:
        remove(target)
    except OSError:
        pass    # a single file is overwritten by the move below
    try:
        compat.replace_file(backup, target)
    except OSError:
        try:
            copy_app(backup, target)    # a file held by another program can still be read
        except OSError:
            return False
    return True


def swap(target: Path, staged: Path, passes) -> str | None:
    """Replace ``target`` with a copy of ``staged``, keeping the old one as ``<target>.previous``.
    ``passes(target)`` -> None when the new one works, else why not. -> None on success; otherwise
    the old one is back in place and the reason is returned. NotPutBack when it can't be put back."""
    backup = target.with_name(target.name + BACKUP_SUFFIX)
    remove(backup)
    compat.replace_file(target, backup)    # on Windows a running exe can be renamed, not overwritten
    try:
        copy_app(staged, target)
        reason = passes(target)
    except OSError as exc:
        reason = f"the new version couldn't be copied in ({exc})"
    if reason is None:
        return None
    if not put_back(backup, target):
        raise NotPutBack(backup, reason)
    return reason


# -- the note the next start shows -----------------------------------------------------------------
def write_note(path: Path, **fields) -> None:
    try:
        path.write_text(json.dumps(fields), encoding="utf-8")
    except OSError:
        pass


def take_note(path: Path | None = None, running: str | None = None) -> str | None:
    """The one-time message about the last update (and delete it), or None."""
    path = path or state_path("update_note.json")
    try:
        note = json.loads(path.read_text(encoding="utf-8"))
        path.unlink(missing_ok=True)
        status, version = note["status"], note["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if status == "ok":
        lines = "".join(f"\n•  {line}" for line in note.get("news", [])[:10])
        return f"Updated to version {version}." + (f"\n\nWhat's new:{lines}" if lines else "")
    if status in ("rolled_back", "failed"):
        return (f"The update to version {version} didn't work and was undone"
                + (f". You are still on version {running}." if running else ".")
                + f"\n\n{note.get('reason', '')}".rstrip())
    if status == "not_put_back":
        return not_put_back_text(version, note.get("old", ""), note.get("name", ""))
    return None   # "pending": the helper never ran; nothing to say


def not_put_back_text(version: str, old: str, name: str) -> str:
    return (f"The update to version {version} didn't work, and the old app couldn't be put back in its place."
            f"\n\nThe old app is here:\n{old}\n\nClose Autobattler Helper, delete \"{name}\" there if it "
            f"exists, and rename the old app to \"{name}\".")


def tell_beside(target: Path, text: str) -> None:
    """Leave the words next to the app too, in case nothing starts."""
    try:
        target.with_name(target.name + " update problem.txt").write_text(text, encoding="utf-8")
    except OSError:
        pass


# -- starting the helper, and being the helper -------------------------------------------------------
def start_helper(staged: Path, target: Path, note: Path, news: list[str], version: str) -> None:
    """Start the new version's helper; it waits for this app to quit, then swaps."""
    write_note(note, status="pending", version=version, news=news)
    command = [str(compat.app_executable(staged)), "--apply-update", "--target", str(target),
               "--staged", str(staged), "--wait-pid", str(os.getpid()), "--note", str(note)]
    try:
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **compat.DETACHED)
    except OSError as exc:
        raise UpdateError(f"The update was downloaded but couldn't be started ({exc}).") from None


def helper_main(argv: list[str], relaunch=compat.launch_app, wait=compat.wait_for_exit) -> int:
    """``--apply-update --target T --staged S --wait-pid N --note FILE``."""
    args = dict(zip(argv[::2], argv[1::2]))
    target, staged, note = Path(args["--target"]), Path(args["--staged"]), Path(args["--note"])
    try:
        details = json.loads(note.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        details = {"version": "?", "news": []}
    if not wait(int(args["--wait-pid"]), QUIT_TIMEOUT_S):
        # The old app is still open (a form was waiting?): swapping under it could lose work.
        write_note(note, status="failed", version=details.get("version", "?"),
                   reason="Autobattler Helper was still open. Nothing was changed.")
        return 1
    start, extra = target, {}
    try:
        reason = swap(target, staged, self_test)
        status = "ok" if reason is None else "rolled_back"
    except OSError as exc:      # the old one couldn't even be moved aside: nothing changed
        status, reason = "failed", f"the old version couldn't be replaced ({exc})"
    except NotPutBack as exc:   # start the old copy where it is, and say where that is
        status, reason, start = "not_put_back", str(exc), exc.backup
        extra = {"old": str(exc.backup), "name": target.name}
        tell_beside(target, not_put_back_text(details.get("version", "?"), **extra))
    write_note(note, status=status, version=details.get("version", "?"),
               news=details.get("news", []), reason=reason or "", **extra)
    try:
        relaunch(start)
    except OSError:
        pass
    shutil.rmtree(staged.parent, ignore_errors=True)  # best effort; a locked file is cleaned next time
    return 0 if status == "ok" else 1


def clean_staging() -> None:
    """Remove what an earlier update left behind (the helper cannot delete its own program)."""
    shutil.rmtree(staging_folder(), ignore_errors=True)
