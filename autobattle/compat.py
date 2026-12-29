"""What differs between Windows, macOS and Linux for the packaged app, its updater and the
game-running check.

Only the packaging, update, game-watching and clipboard code asks the system questions; the rest of the program
stays free of ``sys.platform`` checks. (Window look and the app name/icon are ``gui/app_identity.py``.)
"""

from __future__ import annotations

import os
import ssl
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from workspace_shared import use_part

_clipboard = use_part("clipboard", "autobattle")   # the shared part does the per-system work

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_FROZEN = bool(getattr(sys, "frozen", False))  # running as a PyInstaller-built app

# For subprocess: stops Windows flashing a black console window.
NO_CONSOLE = {"creationflags": 0x08000000} if IS_WIN else {}  # CREATE_NO_WINDOW

# For subprocess: a program that keeps running after the app that started it has quit.
DETACHED = ({"creationflags": 0x00000008 | 0x00000200}  # DETACHED_PROCESS | NEW_PROCESS_GROUP
            if IS_WIN else {"start_new_session": True})


# Python on a Mac has no certificates of its own (the packaged app's bundled Python finds none); the system has.
MAC_CA_FILE = "/etc/ssl/cert.pem"


def tls_context() -> ssl.SSLContext:
    """The certificates for every https download (updates, card pictures, card files): the system's
    file on a Mac, Python's own elsewhere. A bare urlopen would fail in the packaged Mac app."""
    return ssl.create_default_context(cafile=MAC_CA_FILE if IS_MAC and Path(MAC_CA_FILE).is_file() else None)


def resource_path(name: str) -> Path:
    """Locate bundled files both when run from source and from a PyInstaller build."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / name


def app_location() -> Path | None:
    """What an update replaces: the ``.app`` folder on a Mac, the ``.exe`` on Windows.
    None when running from source."""
    if not IS_FROZEN:
        return None
    exe = Path(sys.executable).resolve()
    return exe.parents[2] if IS_MAC else exe


def app_executable(app: Path) -> Path:
    """The program inside an app as ``app_location()`` returns it, or inside a Mac app kept under a longer
    name (``X.app.previous``, the updater's backup)."""
    name = app.name if app.suffix == ".app" else app.stem
    return app / "Contents" / "MacOS" / Path(name).stem if IS_MAC else app


def launch_app(app: Path, *args: str) -> None:
    """Start an app (as ``app_location()`` returns it) so it outlives this program.
    ``args`` are passed to it (on a Mac a second copy is allowed: ``open -n``). A Mac opens only a folder
    named ``.app`` as an app; for a backup under another name the program inside is started itself."""
    if IS_MAC and app.suffix == ".app":
        command = ["open", "-n", str(app)] + (["--args", *args] if args else [])
        subprocess.Popen(command, stdin=subprocess.DEVNULL)  # noqa: S603, S607
    else:
        subprocess.Popen([str(app_executable(app)), *args], stdin=subprocess.DEVNULL, **DETACHED)  # noqa: S603


def own_program(*args: str) -> dict:
    """What ``subprocess`` needs to start a second, windowless copy of this program with ``args`` (entry.py's
    flags): the packaged app itself, or this source copy."""
    program = [sys.executable] if IS_FROZEN else [sys.executable, "-m", "autobattle"]
    return {"args": [*program, *args], "cwd": None if IS_FROZEN else Path(__file__).parents[1], **NO_CONSOLE}


def take_pipes():
    """For a helper copy started with pipes: (what it is told, where it answers), both binary. From then on
    anything the program prints goes nowhere, so a stray ``print`` can't garble an answer. OSError when there
    are no pipes (a windowed Windows program started by hand has none)."""
    told, answers = os.dup(0), os.dup(1)
    if IS_WIN:
        import msvcrt
        for pipe in (told, answers):
            msvcrt.setmode(pipe, os.O_BINARY)
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.close(nowhere)
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
    return os.fdopen(told, "rb"), os.fdopen(answers, "wb")


def give_way() -> None:
    """Put this whole program behind others in line for the processor. If the system refuses, nothing changes."""
    try:
        if IS_WIN:
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)  # this process, BELOW_NORMAL
        else:
            os.nice(10)
    except OSError:
        pass


def unzip_app(archive: Path, folder: Path) -> None:
    """Unpack a downloaded app. A Mac's ``ditto`` keeps what a .app needs (run permission,
    links) which Python's zipfile drops."""
    if IS_MAC:
        subprocess.run(["ditto", "-x", "-k", str(archive), str(folder)], check=True,  # noqa: S603, S607
                       capture_output=True)
    else:
        import zipfile
        with zipfile.ZipFile(archive) as zipped:
            zipped.extractall(folder)


def wait_for_exit(pid: int, timeout_s: float = 60) -> bool:
    """Wait until the program with this id has quit. -> False if it was still running."""
    deadline = time.monotonic() + timeout_s
    if IS_WIN:
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return True   # not running
        try:
            return ctypes.windll.kernel32.WaitForSingleObject(handle, int(timeout_s * 1000)) == 0
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        time.sleep(0.2)
    return False


APP_FOLDER_NAME = "Autobattler Helper"


def user_data_folder() -> Path:
    """The per-user folder for this app's own data (logs, games, card data, update notes)."""
    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / APP_FOLDER_NAME
    if IS_WIN:
        return Path(os.environ.get("APPDATA") or Path.home()) / APP_FOLDER_NAME
    return Path.home() / ".local" / "share" / APP_FOLDER_NAME


def _locked(handle) -> bool:
    """Take the system's lock on this open file now; False when another program has it."""
    try:
        if IS_WIN:
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):   # what the two systems say when it is taken
        return False
    return True


def replace_file(source, target) -> None:
    """os.replace, tried for two seconds on Windows, where a virus scanner may hold a new file for a moment."""
    for _ in range(20 if IS_WIN else 0):
        try:
            return os.replace(source, target)
        except PermissionError:
            time.sleep(0.1)
    os.replace(source, target)


@contextmanager
def only_one(lock_file: Path, wait_s: float = 0):
    """Hold a lock on ``lock_file`` (made if absent, never deleted) so two copies of the app don't change the
    same files at once. BlockingIOError when another copy still holds it after ``wait_s`` seconds. The system
    lets go if a copy crashes."""
    until = time.monotonic() + wait_s
    with open(lock_file, "a+b") as handle:
        while not _locked(handle):
            if time.monotonic() >= until:
                raise BlockingIOError(str(lock_file))
            time.sleep(0.1)
        try:
            yield
        finally:
            if IS_WIN:
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_UN)


def list_programs() -> str | None:
    """What the system prints for the programs running now (``ps`` on Mac and Linux, ``tasklist``
    in CSV form on Windows; neither needs a permission), or None when it could not be asked."""
    command = ["tasklist", "/FO", "CSV", "/NH"] if IS_WIN else ["ps", "-axo", "comm="]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=3,  # noqa: S603
                              stdin=subprocess.DEVNULL, **NO_CONSOLE)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def context_clicks(mac: bool | None = None) -> tuple[str, ...]:
    """The Tk events of a right-click: on a Mac Button-2 (older Tk), Button-3 (Tk 9) and Ctrl-click;
    elsewhere Button-3 (Button-2 is the middle button there)."""
    if IS_MAC if mac is None else mac:
        return "<Button-2>", "<Button-3>", "<Control-Button-1>"
    return ("<Button-3>",)


def zoom_keys(mac: bool | None = None) -> dict[str, tuple[str, ...]]:
    """The Tk key sequences that make a view bigger ("in"), smaller ("out") or reset it, like a browser: Cmd on a
    Mac, Ctrl elsewhere, with + (also "=", which is + without Shift), - and 0, and the number pad's + and -."""
    mod = "Command" if (IS_MAC if mac is None else mac) else "Control"
    return {"in": (f"<{mod}-equal>", f"<{mod}-plus>", f"<{mod}-KP_Add>"),
            "out": (f"<{mod}-minus>", f"<{mod}-KP_Subtract>"),
            "reset": (f"<{mod}-0>", f"<{mod}-KP_0>")}


def navigation_keys(mac: bool | None = None) -> tuple[str, str]:
    """The Tk key sequences for Back and Forward: Cmd+[ and Cmd+] on a Mac, Alt+Left and Alt+Right elsewhere."""
    if IS_MAC if mac is None else mac:
        return "<Command-bracketleft>", "<Command-bracketright>"
    return "<Alt-Left>", "<Alt-Right>"


def write_clipboard(widget, plain: str, html: str | None = None, rtf: str | None = None, on_done=None) -> None:
    """Put `plain` and the formatted versions given (HTML, RTF) on the system clipboard; on_done(ok) is called
    from the window loop when it is there (a Mac: a moment later, off the window thread; elsewhere at once)."""
    _clipboard.write(widget, plain, html=html, rtf=rtf, on_done=on_done)
