# Changelog

## [0.1.0] - 2026-12-11
- First packaged release: a standalone app for Macs with an Apple chip and for Windows. Install it
  once; it finds newer releases by itself and updates in place, keeping the old version as a backup.
- One app, two windows: the main window, and the overlay (File > Open the overlay).
- Card data is not part of the app. File > Import card data from a folder... copies it onto the
  computer once; updates never touch it.
- A self-check (`--self-test`) runs on every build and before every update is installed.
