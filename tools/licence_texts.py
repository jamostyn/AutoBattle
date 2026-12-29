"""The licence texts that travel inside the built app. Run by build_mac.sh and build_exe.ps1.

    python tools/licence_texts.py collect build/licences     before PyInstaller: gathers every text
    python tools/licence_texts.py check TOC build/licences   after it: compares them with what was bundled

Python's own text and those of the build tools come from the Python and the packages that build the
app, so they match the bundled versions; the native libraries' texts are kept in licenses/. Either step
stops the build (exit code 1) when a text is missing, or when the app holds a library with no entry here.
The notices for a person to read are THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import ast
import re
import shutil
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OWN_FILES = ("LICENSE", "THIRD_PARTY_NOTICES.md")

# A shared library's file name -> the texts it brings (files under licenses/; none: Python's own text).
LIBRARIES = (
    (r"(lib)?python[\d.]*(\.dll|\.dylib)?", ("hacl.txt", "expat.txt")),
    (r"lib(ssl|crypto)\b.*", ("openssl.txt",)),
    (r"libffi\b.*", ("libffi.txt",)),
    (r"(lib)?sqlite3.*", ("sqlite.txt",)),
    (r"(lib)?(tcl|tk)(\d.*)?", ("tcltk.txt", "libtommath.txt")),
    # packages that come with Tcl
    (r"(lib)?(itcl|thread|tdbc\w*|tcldde|tclreg)\d.*", ("tcltk.txt",)),
    (r"libtommath.*", ("libtommath.txt",)),
    (r"(libz\.|zlib).*", ("zlib.txt",)),
    (r"libbz2.*", ("bzip2.txt",)),
    (r"liblzma.*", ("xz.txt",)),
    (r"libmpdec.*", ("mpdecimal.txt",)),
    (r"libexpat.*", ("expat.txt",)),
    (r"libzstd.*", ("zstd.txt",)),
    (r"lib(ncurses|panel|menu|form|tinfo).*", ("ncurses.txt",)),
    # Microsoft's runtime: its terms are in the licence of the Windows Python, see collect()
    (r"(vcruntime|msvcp|ucrtbase|api-ms-win-).*", ()),
)
_MODULES = {"PYMODULE", "PYSOURCE", "EXTENSION"}
_TYPES = _MODULES | {"BINARY", "DATA", "SYMLINK", "OPTION", "DEPENDENCY"}
# A file in a package's metadata folder that is a licence text or a notice.
_TEXT_NAME = re.compile(r"^(licen[cs]e|copying|notice|authors)([.\-_].*)?$", re.I)


def _stop(problems):
    if problems:
        raise SystemExit("Licence texts: the build stops.\n  " + "\n  ".join(problems))


def build_packages(root=ROOT):
    """The names pinned in requirements-build.txt."""
    lines = (root / "requirements-build.txt").read_text(encoding="utf-8").splitlines()
    return [m[1] for m in (re.match(r"([A-Za-z0-9._-]+)==", line) for line in lines) if m]


def package_texts(dist):
    """The licence files an installed package carries in its own metadata folder."""
    found = []
    for entry in dist.files or []:
        parts = entry.parts
        if len(parts) >= 2 and parts[0].endswith(".dist-info") and _TEXT_NAME.match(parts[-1]):
            found.append(Path(str(dist.locate_file(entry))))
    return [path for path in found if path.is_file()]


def python_text(folders):
    for folder in folders:
        if (Path(folder) / "LICENSE.txt").is_file():
            return Path(folder) / "LICENSE.txt"
    return None


def collect(dest, root=ROOT, folders=None, distribution=metadata.distribution, windows=sys.platform == "win32"):
    """Fill ``dest`` with every text; every missing one is named at once."""
    dest, problems = Path(dest), []
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)

    def add(source, folder=""):
        (dest / folder).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest / folder / Path(source).name)

    for name in OWN_FILES:
        if (root / name).is_file():
            add(root / name)
        else:
            problems.append(f"{name} is missing")
    for name in sorted({text for _, texts in LIBRARIES for text in texts}):
        if (root / "licenses" / name).is_file():
            add(root / "licenses" / name)
        else:
            problems.append(f"licenses/{name} is missing")
    python = python_text(folders or (sysconfig.get_paths()["stdlib"], sys.base_prefix))
    if python is None:
        problems.append("this Python has no LICENSE.txt")
    else:
        add(python, "Python")
        if windows and "Microsoft" not in python.read_text(encoding="utf-8", errors="replace"):
            problems.append("this Windows Python's LICENSE.txt says nothing about the Microsoft runtime it includes")
    for name in build_packages(root):
        try:
            package = distribution(name)
            texts = package_texts(package)
        except metadata.PackageNotFoundError:
            texts = []
        if not texts:
            problems.append(f"no licence text in the installed package {name}")
        for text in texts:
            add(text, f"{name}-{package.version}")
    _stop(problems)


def bundled(toc):
    """``(name, type)`` of everything in PyInstaller's table of contents (a Python literal)."""
    found = []

    def walk(item):
        if isinstance(item, tuple) and len(item) == 3 and item[2] in _TYPES and isinstance(item[0], str):
            found.append((item[0], item[2]))
        elif isinstance(item, (list, tuple)):
            for part in item:
                walk(part)

    walk(ast.literal_eval(Path(toc).read_text(encoding="utf-8")))
    return found


def check(toc, dest, owners=None):
    """Stop when the app holds a library or a package whose text ``dest`` lacks."""
    dest, problems = Path(dest), []
    entries = bundled(toc)
    if not any(kind in _MODULES for _, kind in entries):
        problems.append(f"nothing could be read from {toc}")
    owners = metadata.packages_distributions() if owners is None else owners
    for name, kind in entries:
        file = re.split(r"[/\\]", name)[-1]
        if kind == "BINARY" and not (file.endswith(".pyd") or "lib-dynload" in name or ".cpython-" in file):
            texts = next((t for pattern, t in LIBRARIES if re.fullmatch(pattern, file, re.I)), None)
            if texts is None:
                problems.append(f"the app holds {name}, a library with no licence entry")
            else:
                problems += [f"{text} is missing for {name}" for text in texts if not (dest / text).is_file()]
        elif kind in _MODULES:
            for owner in owners.get(re.split(r"[/\\.]", name)[0], []):
                if not list(dest.glob(f"{owner}-*")) and not list(dest.glob(f"{owner.replace('_', '-')}-*")):
                    problems.append(f"the app holds {name} from the package {owner}, whose text was not collected")
    _stop(sorted(set(problems)))


def main(argv):
    if len(argv) == 3 and argv[1] == "collect":
        collect(argv[2])
    elif len(argv) == 4 and argv[1] == "check":
        check(argv[2], argv[3])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
