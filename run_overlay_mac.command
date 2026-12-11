#!/bin/bash
# Double-click launcher for Mac: starts the Autobattler Helper overlay, then closes this Terminal window.
cd "$(dirname "$0")" || exit 1

# Run a command in its own session (setsid), cut off from this window, so
# closing the window neither asks "terminate running processes?" nor stops it.
detached() {
    python3 -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' "$@" &
}

# The app. Its messages go to overlay.log (git-ignored) so errors can be found.
detached python3 -m autobattle.gui.overlay < /dev/null > overlay.log 2>&1

# Close this window half a second after this script exits. The window is
# found by its terminal device (tty), so no other Terminal window is touched.
detached osascript \
    -e 'on run argv' \
    -e '  delay 0.5' \
    -e '  tell application "Terminal"' \
    -e '    repeat with w in windows' \
    -e '      try' \
    -e '        if tty of selected tab of w is (item 1 of argv) then close w' \
    -e '      end try' \
    -e '    end repeat' \
    -e '  end tell' \
    -e 'end run' \
    "$(tty)" < /dev/null > /dev/null 2>&1
exit 0
