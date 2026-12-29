# Third-party notices

Autobattler Helper itself is under the MIT licence (`LICENSE`). The program uses only Python's standard
library. The built apps also carry the parts below, which come with the Python that builds them and with
the build tool.

Every built app holds a `licenses/` folder with `LICENSE`, this file and the licence texts. The build
(`tools/licence_texts.py`) takes Python's text and the build packages' texts from the Python that builds
the app, so they match its versions, and copies the other texts from this project's `licenses/` folder
(published licences, not read from the bundled binaries). The build stops when a text is missing, or when
the app holds a library that has no entry.

## What the built apps bundle

The release builds use Python 3.12 (Tcl/Tk 8.6 on a Mac) and the packages pinned in
`requirements-build.txt`. The list below is inferred from how that Python is put together and from what the
program imports; it has not been read off a finished build.

| Part | Mac | Windows | Licence | Text in the app |
|---|---|---|---|---|
| Python and its standard library | yes | yes | PSF | `licenses/Python/LICENSE.txt` |
| HACL* (hash code inside Python) | yes | yes | MIT | `licenses/hacl.txt` |
| Expat (inside Python) | yes | yes | MIT | `licenses/expat.txt` |
| Tcl/Tk (the window toolkit) | yes | yes | Tcl/Tk (BSD-style) | `licenses/tcltk.txt` |
| LibTomMath (inside Tcl) | yes | yes | public domain | `licenses/libtommath.txt` |
| OpenSSL 3 | yes | yes | Apache-2.0 | `licenses/openssl.txt` |
| libffi | from macOS or bundled | yes | MIT | `licenses/libffi.txt` |
| zlib | yes | yes | zlib | `licenses/zlib.txt` |
| bzip2 | if bundled | yes | BSD-style | `licenses/bzip2.txt` |
| XZ / liblzma | yes | yes | public domain / 0BSD | `licenses/xz.txt` |
| mpdecimal | yes | yes | BSD | `licenses/mpdecimal.txt` |
| SQLite | only if bundled | only if bundled | public domain | `licenses/sqlite.txt` |
| ncurses | only if bundled | no | MIT-style | `licenses/ncurses.txt` |
| Zstandard | only with Python 3.14 or later | only with Python 3.14 or later | BSD | `licenses/zstd.txt` |
| Microsoft C runtime (`vcruntime140.dll` and related) | no | yes | Microsoft's terms for redistribution | the Windows additions in `licenses/Python/LICENSE.txt` |
| PyInstaller's start-up program and its own run-time files | yes | yes | GPL-2.0-or-later with an exception for built apps; some run-time files Apache-2.0 | `licenses/pyinstaller-<version>/` |
| PyInstaller community hooks | if a run-time hook is used | if a run-time hook is used | GPL-2.0-or-later / Apache-2.0 | `licenses/pyinstaller-hooks-contrib-<version>/` |

The other build packages (altgraph, macholib, packaging, setuptools) are not expected inside the app; their
licence texts are included all the same.

Microsoft's runtime files are not under the MIT licence; the Microsoft terms in `licenses/Python/LICENSE.txt` apply
to them.

## Pictures, sounds, fonts and data

| What | Origin | Licence |
|---|---|---|
| `assets/app.icns`, `assets/app.ico`, `assets/app.png`, the window icon | drawn in code by `autobattle/gui/app_identity.py`, written to files by `tools/make_icon.py`; no game art | the project's own, under `LICENSE` |
| Other pictures drawn in the windows (shapes and symbols) | drawn in code | the project's own, under `LICENSE` |
| Sounds | none | |
| Fonts | none shipped; the computer's own fonts are used | |
| Game card data and card pictures | **not shipped**, neither in the source nor in the apps | they belong to the game's owner |

Card pictures and card data stay in folders that are never part of a release. The app downloads pictures
while it runs, onto the user's own computer.
