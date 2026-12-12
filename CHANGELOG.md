# Changelog

## [0.1.5] - 2026-12-11
- When a game's log shows a card created with different stats or tier than the card file (the game changed
  the card), fights of that game use the log's values for minions made from that card during the fight
  (comebacks, summons, copies). The difference is listed under Help > Card data problems.
- Long chains of summons are now cut only after 1,000 summoning effects (was 100), and chains that deep
  really run: before, a chain about 140 effects deep stopped early and was counted as a tie without notice.
- A battle stopped by a mistake in the program is no longer counted as a tie: it is left out of the odds and
  the results (and the overlay line) say how many battles it happened to.
- "Whenever you would summon a minion with no room" effects now fire once per summon that has minions left
  over, as in the game (before: once per minion left over, so twice as often for "summon two"). An effect
  can still be set to fire for each minion left over (new box in the effect form). A summon's own "for each
  that doesn't fit" part still counts every minion.
- New effect targets for "set off a neighbour's deathrattle": a random neighbour with a deathrattle (kept for
  the extra runs of the same deathrattle) or both neighbours.
- The limit on long summon chains counts summoning effects, not minions.
- Card effects changed in the card data: import card data again after updating.

## [0.1.4] - 2026-12-11
- Test copies ("Save a test copy", `--out FOLDER` on the command line) go to a folder you choose with
  File > Choose test-copy folder.... Until you choose, the installed app uses the exports folder in your
  data folder, and the first "Save a test copy" offers to pick one. The confirmation names the folder.
- File > Reset test-copy folder to default and Reset data folder to default undo those choices (each
  only while set; nothing is moved or deleted; the data folder reset applies after a restart).

## [0.1.3] - 2026-12-11
- One data folder for your saved game logs and game records, used the same way by the installed app and
  by the source copy. New File > Choose data folder...: pick the folder once, and the app uses it from the
  next start (the overlay's log saving and game records too). If the old default folder holds logs or
  records the new one lacks, the app offers once to copy them over; nothing is moved, deleted or overwritten.
- Game replay: Read, and opening the Game replay tab, look for new games again, so a game you just played
  is in the list without pressing "Look again".

## [0.1.2] - 2026-12-11
- Summons can go up to 100 per effect (some golden and Undead builds summon more than the board
  holds; the extra still count for effects that use them). A chain that tries more than 100 is cut
  and the fight's results say the odds are not exact.
- No pop-up at start-up for a bad card-data entry: skipped entries show in the status line and in
  Help > Card data problems.
- Each release now has one draft on GitHub instead of two.

## [0.1.1] - 2026-12-11
- The Minions tab lists every Battlegrounds minion from the card catalog (read-only, with a
  Catalog / Custom column; golden versions behind "Show golden"). Copy makes an editable custom
  minion; your own minions still show alongside.
- Golden minion pictures show straight after importing card data, without restarting.
- The Tavern tab says plainly when the shop rules are missing instead of failing quietly.
- Fixes for window objects being freed from background work (could crash on closing windows).

## [0.1.0] - 2026-12-11
- First packaged release: a standalone app for Macs with an Apple chip and for Windows. Install it
  once; it finds newer releases by itself and updates in place, keeping the old version as a backup.
- One app, no separate launchers. The overlay opens by itself when Hearthstone starts and closes
  when it quits (File menu: open or close it by hand, or turn the automatic opening off).
- Card data is not part of the app. File > Import card data from a folder... copies it onto the
  computer once; updates never touch it.
- A self-check (`--self-test`) runs on every build and before every update is installed.
