# Changelog

## [0.1.24] - 2026-12-29
- The app now has a licence (MIT) and carries the licences of the parts it includes.
- A hero power that says it unlocks on a later turn is no longer used in fights before that turn (yours or the opponent's). This could make the odds badly wrong.
- Card data: two minions' deathrattles were missing. Import the card data again after updating (File > Import card data from a folder...) to get them.
- If an update fails and another program (such as a virus scanner) is holding a file, the old app is still put back; if it can't be, the old copy is started and you are told where it is. Saving files on Windows now waits a moment for a file that is held.
- On a Mac, pressing or dragging the overlay, however long, no longer leaves the app's main window over the game: the game gets its focus back.
- The overlay no longer covers the app's own windows: while you use the app it goes behind them, and it comes back on top as soon as the game (or anything else) is in front. A Best order window opened from the overlay stays in front together with it. The system's own choose-a-file window can still end up under the overlay: drag the overlay aside.

## [0.1.23] - 2026-12-19
- Trackpad two-finger scrolling now works everywhere on the Mac (and the mouse wheel in every scrolling part of the app).
- Saved games are upgraded to a new record format that keeps every step of each turn. The old file of each game is kept beside it; a game that can't be upgraded safely is left as it was and named in the main window.

## [0.1.22] - 2026-12-18
- Game replay shows every opponent each turn (hero, health, armor, tier, place, last board seen and its minion types) and your gold and tier on every refresh.

## [0.1.21] - 2026-12-18
- Tables now copy as real tables that paste into Word, Excel and email.

## [0.1.20] - 2026-12-17
- The overlay's best order shows its card pictures as soon as it appears, instead of seconds later. Updating no longer waits forever on a hidden pop-up.

## [0.1.19] - 2026-12-17
- The overlay's best order now shows card pictures in its normal one-line view too, not only in Show details.

## [0.1.18] - 2026-12-17
- (0.1.17 was built but never published; this release includes it.) The Minions page shows many more minions at once, with a Card size slider (and Cmd/Ctrl + and −) and a box with the selected card's details; it loads faster. The overlay's best order now shows minion pictures, clears when a new game starts, and marks the stronger of two copies of the same minion. Battle replay: 'Show me a win / loss / tie' finds and plays a battle of that fight that ended that way.

## [0.1.16] - 2026-12-15
- Dragging the overlay no longer opens its menu: the menu opens on a click without moving, or a right-click.

## [0.1.15] - 2026-12-15
- Every text the app shows can now be selected and copied (Cmd/Ctrl+C or right-click), and error messages have a Copy button. The Minions page shows each minion's full card picture beside its details, in tier order with tier headings; duplicate reprints and doubled keywords are gone. Scrolling with a trackpad or mouse no longer jitters at the top or bottom of the Minions, Tavern and best-order lists.

## [0.1.14] - 2026-12-15
- The overlay opens again: since 0.1.12 it failed to open every time (by itself and from the File menu), which also stopped the app's automatic game saving until a restart. If the overlay ever can't open, the app now says why in a message you can copy. Error and info pop-ups can now be selected and copied, with a Copy button.

## [0.1.13] - 2026-12-15
- Card pictures: many minions showed only their name because their saved picture had been cut short when it was downloaded. The app now treats a damaged picture as missing and downloads it again, a download that stops early is refused instead of saved, and File > Import card data no longer copies damaged pictures (it says how many it left out).
- Minions tab cards show the minion's artwork instead of the whole card shrunk to an unreadable size.
- Minions tab cards: a line under the cards says how many minions have no picture, with "Retry now".
- Minions tab: older sets' copies of a Battlegrounds minion with the same name are hidden unless "Show old copies" is ticked.

## [0.1.12] - 2026-12-15
- The Minions tab now shows minions as cards (picture, name, tier, types, rules text, keywords, attack and health) instead of a table. Cards fill the window's width and scroll smoothly; search, tier, type and golden filters work as before; click selects, double-click edits, arrow keys move. "Show as: Table" brings back the old table.
- New setting, off by default: File > "Show the best order in the overlay". When on, after each fight the overlay works out the best order of your minions in the background and shows it inside itself (the minions in that order, the ones to move marked, and how many points of win chance it gains over the order you played; or that yours was already the best). No extra window.
- Every game is now saved by itself. Before, games were only saved while the overlay was open and following the log, so games played with the app or overlay closed were never saved. Now the app saves every game from every game log when it starts and every few minutes after, whether or not the overlay is open. Nothing is saved twice, and a game cut short is saved as unfinished and completed later.

## [0.1.11] - 2026-12-15
- Odds: a minion with "has all minion types" now counts as every type, so effects for one type reach it.
- Odds: a hero power that acts at the start of a fight through a mark on a minion now acts before the minions'
  own start-of-fight effects, as in the game.
- Odds: both players' hero powers now act at the start of a fight before any minion does, as in the game (one
  side's minions could act before the other side's hero power, which gave ties that can't happen).
- Card data: a minion that buffs another Pirate whenever a card is added to your hand was missing (fights that were
  winnable showed no chance).
- Import the card data again after updating: the first, second and last fixes need the new card data.

## [0.1.10] - 2026-12-14
- Overlay: "Best order, last fight" under the odds opens the Best order window for the newest fight: the ten best
  orders of your minions against that opponent, with pictures and numbers. Only one Best order window is open at a
  time, from the overlay or the Game replay tab.
- Card data: a minion whose attack also hits the target and a minion beside it with its full Attack was missing, so
  the odds could show almost no chance in winnable fights. Another minion that grows when a friend dies was missing
  too. Both come with the card data: import it again after updating.

## [0.1.9] - 2026-12-14
- Mac: card pictures (fight replays, overlay) and card files for other game versions download again. They
  failed without a word, so most minions showed only their name.
- A picture that can't be fetched is tried again every minute instead of only after a restart. The fight replay
  window says how many minions have no picture and why, with a "Retry now" button.
- Odds no longer go wrong when your card data is older than a game patch, for cards whose current amount the game
  log shows: the game's own number is used. Import the card data again after updating to get this.

## [0.1.8] - 2026-12-13
- Groundwork for card-data updates for invited people (sign-in with a GitHub account). It isn't switched on yet, so
  nothing of it shows.
- Two open copies of the app no longer save over each other's minions and warbands. A second copy says the app is
  already open and closes. If anything else changed the saved library meanwhile, that is never written over: what you
  see is saved in a file of its own beside it, and a message and a line at the top of the window name the file.
- Game replay: a fight with a Deity gave different odds when you opened it a second time, because the Deity was left out.
  The same could happen to "Best order" and, in Duos, to the overlay's improved odds during a fight. Fixed.
- After updating, import the card data again (File > Import card data from a folder...): some cards need this version.
  In 0.1.7 the new card data works as before, with those cards marked "(missing)".
- Effect form: "Remove keywords" can take only the keywords you tick. New: make your tavern spells give more, get cards,
  "Whenever a card is added to your hand", "After this, attacked, kills its attacker", and +attack/+health for the
  left-most minion in your hand. A "this game" bonus can count as a tavern spell.

## [0.1.7] - 2026-12-13
- After updating, import the card data again (File > Import card data from a folder...). Update first: version 0.1.6
  and older don't understand the newest card data and would leave a bonus out without saying so.
- Games saved by this version can't be opened by older versions.
- Game replay > "Best order": for a fight you pick, the app tries every left-to-right order of your minions against the
  board you really met (up to 5,040) and lists the ten best, with win, tie, loss, damage, the difference from the order
  you played and which minions to move. It says which of them can't be told apart. A full board takes about half a
  minute to a minute and a half, longer for very busy fights; a first list shows within seconds and you can stop at any
  time. Solo and Duos.
- Average damage respects the game's limit on how much one fight can deal (before, a big win could show 20 where the
  game deals at most 10). The limit is read from the game log, for solo and Duos; the win, tie and loss odds are the same.
- Effect form: a "this game" bonus can reach every minion, with or without a type, also ones summoned later.
- A minion that attacks twice: "once you have space" effects now wait for its second attack, as in the game.
- Card data made for a newer version: a card effect this version doesn't know is skipped, listed under Help > Card
  data problems and marked "(missing)" in the overlay. Before, it could stop the whole fight or be dropped silently.
- Fights where a side starts with no minions now get odds (a 100% loss, win or tie, unless an effect at the start of
  the fight changes that). Before, the overlay kept waiting for a fight. They also appear in the Game replay's fight
  list, "Watch this fight" and saved games.
- Saved warbands keep working when new card data renames a minion or no longer has it: the old name is still
  understood, and Help > Card data problems says so. Your saved file is not changed.
- Odds and average damage show two decimals wherever a fight is tracked: the overlay (both views), Duos, the
  Game replay and the Battle tab. "0%" and "100%" mean exactly none and all; anything rarer than 0.01% shows
  as "<0.01%". The overlay keeps its width while the numbers update. Saved games keep two decimals too.
- File > Import card data from a folder... no longer touches your own minions and warbands. Before, if the chosen
  folder held a saved library (`library.json`), it replaced yours. The summary now says when there was one.
- The same import no longer takes effect scripts (programs) from the folder, and says so if it meets any; the card
  effects are plain data and need none. Scripts you put in your own effects folder still work.
- Updates are fetched only from GitHub's exact addresses, also after a redirect (before, an address that merely
  ended in the same letters would have passed).

## [0.1.6] - 2026-12-13
- If you are updating from 0.1.3: import the card data again after updating (File > Import card data from a folder...).
- Back and Forward buttons at the top left of the main window (Cmd+[ and Cmd+] on a Mac, Alt+Left and
  Alt+Right on Windows). They retrace where you were: the tab, and the minion, player card, warband, Tavern page
  and Odds minion, or the game log, game and turn you had chosen. Picks in quick succession count as one step;
  places that no longer exist are skipped; nothing is changed or lost by moving.
- Windows can no longer be made so small that something is cut off or overlaps: every window and pop-up
  window now has a smallest size taken from what it holds, and never asks for more than a small laptop screen.
  Long lists and texts scroll instead of making the window taller; buttons always stay visible.
- The main window opens at a normal size but can be made as small as its content allows (before, 1000 x 600
  was a fixed guess that cut the Warbands tab).
- Tavern odds page scrolls when the window is short, and its three small tables for the picked minion are now pages (by tier, by turn, by refresh).
- Warbands tab: the player-cards box sits under "Add minions", so the tab is shorter.
- Battle replay window: the picture of both boards scrolls in a smaller window, and the two attack lists are
  pages beside it.
- Effect form: the fields scroll, Add effect / Cancel always show, drop-downs are wide enough for their choices.
- The overlay's details view is smaller (pictures shrink on short screens), the hovered card shows beside the
  lists instead of below them, and the overlay is moved back onto the screen when it grows.
- Game replay: the divider can no longer squeeze either side to nothing.
- Tabs are ordered Minions, Player cards, Warbands, Battle, Tavern, Game versions, Game replay. Menus and button
  groups follow what they act on: File (data entries, then overlay entries), overlay right-click menu,
  Minions ("Selected minion", "All minions"), Game replay (all logs, chosen log, chosen turn).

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
