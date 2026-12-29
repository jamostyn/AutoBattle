# Autobattler Helper

A practice tool for autobattler games. Design your own minions, arrange them
into warbands, and simulate battles between two warbands to see win odds.
No game art or card data is included in the releases.

## Install once, then it updates itself
Download the file for your computer from the newest release at
https://github.com/jamostyn/AutoBattle/releases (nothing else is needed, not even Python):

- **Mac with an Apple chip:** `AutobattlerHelper-mac-arm64.zip`. Unzip it, drag
  "Autobattler Helper" into your Applications folder, and open it from there.
- **Windows:** `AutobattlerHelper-windows-x64.exe`. Put it in a folder you own
  (for example `C:\Users\<you>\AutobattlerHelper`) and double-click it.

The app is not signed (signing costs money), so the first time:
- **Mac:** right-click the app, choose Open, then Open again in the box. If the Mac still
  refuses, go to System Settings > Privacy & Security and choose "Open Anyway" for it.
  Later opens are normal.
- **Windows:** SmartScreen may say "unknown publisher": choose More info, then Run anyway.

After that, the app looks for a newer release by itself (at most once a day) and says what is
new; the Help menu's "Check for updates..." checks at once. Updating keeps the old version
next to the new one as a backup and puts it back if the new one doesn't start. Your library,
saved logs and card data are never touched by an update.

## Card data
Releases carry no card data (no card names, text or pictures). The app reads them from a folder
on your computer; until they are there the app tells you so. Put them there once with
File > Import card data from a folder... and pick the folder that holds `cards/cards.json`,
`effects/`, `card_art/` and `tavern_rules.json` (or the project folder that contains it).
Your own minions and warbands (`library.json`) are never replaced, and effect scripts in the folder are not taken.
Copying again later brings in new cards and pictures and skips what is already there.
The same copy works without a window: `python3 -m autobattle.card_data_import FOLDER`.
Where the app keeps it: `card_data` inside the data folder (Mac: `~/Library/Application Support/Autobattler Helper/`,
Windows: `%APPDATA%\Autobattler Helper\`), next to the saved logs.

## Overlay
The overlay (a small window that stays on top of the game) opens by itself when Hearthstone starts
and closes when it quits. File > "Open the overlay when Hearthstone starts" turns that off; File >
Open the overlay / Close the overlay does it by hand. If you close it yourself while the game runs,
it stays closed until the game next starts.

## Run from source
Needs Python 3.10 or newer with tkinter (included in the python.org installers for Windows and
Mac). Nothing else to install.

- Mac: run `python3 -m autobattle` in this folder.
- Windows: run `py -3 -m autobattle` in this folder.
- From source the card data is read from this folder's `data/` instead.
- Licence: MIT (`LICENSE`); the parts the built apps bundle: `THIRD_PARTY_NOTICES.md`.
- Build the app yourself: `bash build_mac.sh` (Mac) or `powershell -ExecutionPolicy Bypass -File build_exe.ps1` (Windows).

## Battle replay viewer
In the Game replay tab: read a log (or open any saved game, test copy or raw Power.log with "Other file ..."), pick a turn, press "Watch this fight". Both boards show as cards with pictures (fetched into the card-data folder's `card_art/` when the app runs) and rules text; the attacker and target are outlined and joined by an arrow. "Play" runs a simulated fight step by step (play, pause, step, speed); "Simulate outcomes" fights the board many times and shows win/tie/loss counts and damage. "Show me a win / loss / tie" and "Find one" look through random battles of that fight for one that ended that way and play it (it says plainly when none came up). These are the simulator's own numbers: a real game can only show what is possible, never the odds.

## Saved game logs
The game deletes its oldest logs each time it starts. The app and the
overlay copy every log they can see into the saved-logs folder (private, outside the code folder: `<data folder>/logs/`, see `docs/DATA_FORMATS.md`), so the
Game replay and import lists keep old games. A log is only saved while the
app or overlay is open: open one of them after each play session.

In the Game replay tab, mark each log Keep or Get rid of; every log starts
undecided, and "Show: undecided" lists the ones you haven't decided on.
"Delete 'get rid of' copies" removes only the app's saved copies, after
asking.

## The overlay in detail
A small window that stays on top of the game and shows your warband, the
tavern (minions and its spell) and the last opponent you fought (their hero
and warband as the fight began), updated once a second, each card as its
picture with the name under it. Hover a minion to see its whole card and rules text. Pictures are
downloaded once from HearthstoneJSON's art site and kept in
the card-data folder's `card_art/`; the text needs the card file (`cards/cards.json` there).
Offline it still shows names (and text, if the card file is there). It opens by
itself with the game (see "Overlay" above).
Drag it anywhere; the ≡ button (or right-click) chooses a log file and how
see-through it is. The game must have Power logging on: see "Turning it on"
in `docs/DATA_FORMATS.md`. Play the game in windowed or borderless mode if
the overlay hides behind it. Not yet tried on Windows.

## Use
The window has six tabs:
1. **Minions** - table of your minions with search and tier/type filters.
   Add, edit (double-click), copy, delete; manage minion types.
2. **Player cards** - cards a player owns that are not minions (hero powers,
   trinkets, anomalies, quest rewards, hidden rules, player enchantments),
   and cards attached to minions, with their effects in combat. Import creates them from the card file, without
   effects.
3. **Warbands** - your warbands on the left, the chosen board in the middle,
   minions to add on the right. Reorder, remove, and set buffed stats per minion.
   **Import from game...** reads a combat from the game's own log (`Power.log`)
   and saves both boards as warbands. With the card file (`cards/cards.json` in the card-data folder)
   (see docs/DATA_FORMATS.md), new cards become minions automatically (stats,
   types, keywords; add effects yourself); without it you match each card
   once. The hand is imported and shown
   too, but not simulated yet.
4. **Battle** - pick warband A and B for win odds, or a text play-by-play of one battle.
5. **Game versions** - the game builds your imported warbands came from.
   Download each build's card file, then compare two builds: which cards'
   stats, tier, types, mechanics or text changed (by default only cards in
   your library).
6. **Game replay** - pick a game log, then a game (the heroes you were
   offered and the one you played) and a turn: every tavern you saw (with
   its spell), what you bought and sold, when you levelled, who you fought,
   both boards, each attack and who won. Cards the log kept hidden are named
   from the card file if you have it. "Watch this fight" plays the chosen
   turn's fight in the simulator; "Best order" looks for the ten best
   left-to-right orders of your minions in it.

Minion effects: triggers such as start of combat, deathrattle, avenge,
Rally, "after a friend dies" and "once you have space", and actions such as
summon, +stats, give a keyword, damage, destroy, attack immediately and a
custom effect file. The full lists are in `autobattle/vocabulary.py`
(`TRIGGERS`, `ACTIONS`). See `docs/CUSTOM_EFFECTS.md` for effect files.

Everything is saved to `library.json` in the card-data folder after each change.
The battle rules are listed in `docs/COMBAT_RULES.md`.
