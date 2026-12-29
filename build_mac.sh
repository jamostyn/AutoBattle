#!/bin/bash
# macOS (Apple chip): builds "dist/Autobattler Helper.app", a normal double-clickable Mac app that
# doesn't need Python to run, plus the two files a release publishes:
#   dist/AutobattlerHelper-mac-arm64.zip         the app, zipped
#   dist/AutobattlerHelper-mac-arm64.zip.sha256  its checksum (the app's updater checks it)
# Run from Terminal:
#
#     bash build_mac.sh
#
# Then drag "dist/Autobattler Helper.app" into your Applications folder.
# The build tool is installed into a private .venv-build folder here, not system-wide, at the
# versions pinned in requirements-build.txt. The app is not signed (that costs money), so the
# first open needs right-click > Open.

set -euo pipefail
cd "$(dirname "$0")"

ZIP="AutobattlerHelper-mac-arm64.zip"

PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then
    echo "Python 3 isn't installed. Get it from https://www.python.org/downloads/"
    exit 1
fi
if ! "$PY" -c "import tkinter" 2>/dev/null; then
    echo "This Python doesn't include Tkinter (the window toolkit)."
    echo "Fix: install Python from https://www.python.org/downloads/"
    echo "     or, with Homebrew:  brew install python-tk"
    exit 1
fi

if [ ! -x ".venv-build/bin/python" ]; then
    "$PY" -m venv .venv-build
fi
.venv-build/bin/python -m pip install --quiet -r requirements-build.txt

if [ ! -f "assets/app.icns" ] || [ ! -f "assets/app.png" ]; then
    .venv-build/bin/python tools/make_icon.py
fi

# PyInstaller keeps its cache inside the project (build/ is ignored by git), not in the home folder.
export PYINSTALLER_CONFIG_DIR="$PWD/build/.pyinstaller-cache"
# The licence and the third-party texts that go inside the app; the build stops when one is missing.
.venv-build/bin/python tools/licence_texts.py collect build/licences
.venv-build/bin/python -m PyInstaller --noconfirm --clean --windowed \
    --target-architecture arm64 \
    --name "Autobattler Helper" \
    --icon assets/app.icns \
    --add-data "assets:assets" \
    --add-data "build/licences:licenses" \
    --add-data "autobattle/example_effects:autobattle/example_effects" \
    --collect-submodules autobattle \
    --collect-submodules workspace_shared \
    --osx-bundle-identifier local.autobattlerhelper.app \
    run.py

.venv-build/bin/python tools/licence_texts.py check "build/Autobattler Helper/Analysis-00.toc" build/licences

APP="dist/Autobattler Helper.app"
# The built app must start and pass its own check (no window opens), and be able to start the helper
# copies of itself that a best-order search uses (not part of --self-test: the updater runs that one).
"$APP/Contents/MacOS/Autobattler Helper" --self-test
"$APP/Contents/MacOS/Autobattler Helper" --check-helpers

rm -f "dist/$ZIP" "dist/$ZIP.sha256"
ditto -c -k --keepParent "$APP" "dist/$ZIP"
(cd dist && shasum -a 256 "$ZIP" > "$ZIP.sha256")

echo
echo "Built: $APP"
echo "Release files: dist/$ZIP and dist/$ZIP.sha256"
echo "Drag the app into Applications, or run:  open \"$APP\""
