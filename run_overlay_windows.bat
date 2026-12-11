@echo off
rem Double-click launcher for Windows: opens the Autobattler Helper overlay (untested on Windows).
cd /d "%~dp0"
start "" pyw -3 -m autobattle.gui.overlay
