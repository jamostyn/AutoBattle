# Changelog

## [0.1.1] - 2026-12-11
- The Minions tab lists every Battlegrounds minion from the card catalog (read-only, with a
  Catalog / Custom column; golden versions behind "Show golden"). Copy makes an editable custom
  minion; your own minions still show alongside.
- Golden minion pictures show straight after importing card data, without restarting.
- The Tavern tab says plainly when the shop rules are missing instead of failing quietly.
- Fixes for window objects being freed from background work (could crash on closing windows).

## [Unreleased]
- The Minions tab lists every Battlegrounds minion from the card data (read-only; "Show golden" shows the
  golden ones) next to your own minions. Copy makes an editable version, and catalog minions can be used
  in warbands and battles.
- Older golden minions found their pictures only after a restart when card data was imported while the app ran; fixed.

## [0.1.0] - 2026-12-11
- First packaged release: a standalone app for Macs with an Apple chip and for Windows. Install it
  once; it finds newer releases by itself and updates in place, keeping the old version as a backup.
- One app, no separate launchers. The overlay opens by itself when Hearthstone starts and closes
  when it quits (File menu: open or close it by hand, or turn the automatic opening off).
- Card data is not part of the app. File > Import card data from a folder... copies it onto the
  computer once; updates never touch it.
- A self-check (`--self-test`) runs on every build and before every update is installed.
