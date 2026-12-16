# Architecture

Dependencies point downward only. A file may use files below it, never above.
Exception: `tools/` scripts (run by hand, never imported by the app) may draw image files offline; they open no window and start no thread.

| Part | Owns | May depend on |
|---|---|---|
| `autobattle/gui/app.py` | Program start (one open copy per library: `only_copy`), main window, the seven tabs, refreshing tabs on change, the Back / Forward bar (`notebook.navigator`) | the tabs, navigation, card_file, custom, library, log_saver, models |
| `autobattle/gui/replay_tab.py` | Game replay: pick a log (the game's or a saved copy) or a saved game record, a game, a turn; shows the game (hero choice) or that turn as text (reads the log in the background); "Save game records" converts the chosen log | card_file, game_story, game_record, log_archive, export_game, battle_view, widgets |
| `autobattle/gui/battle_view.py` | The battle replay window ("Watch this fight" in the Game replay tab, any Power.log-format file): both boards as cards (picture, numbers, keywords, rules text), attacker/target highlight and arrow, a row saying how many minions have no picture with "Retry now" (shown only then), Play (play/pause/step/speed/new random battle) and Simulate outcomes; the real attack list as text. Draw helpers (`slot_x`, `arrow_points`) are pure | art_loader, card_art (kind), card_effects, card_file, replay_file, replay_fight, duos, duos_odds, battle_capture, widgets |
| `autobattle/gui/best_order_window.py` | The "Best order" window (Game replay tab): the order played on top, the ten best under it, drawn on two canvases; runs `best_order.Search` through `in_background` and looks at it on its own timer; Stop, and closing, stop the search. Opened only through its `open_order_window` (the Game replay tab and the overlay's "Best order, last fight" link), which keeps the one open window: a second is refused and the first lifted. Opened with `open_beside`, so the app and overlay stay usable | best_order, order_text, order_search, art_loader, card_art (kind), widgets |
| `autobattle/best_order.py` | One best-order question, no window: the chosen fight from its file (solo or Duos), its boards, the cards the simulator handles roughly or not, the running `Search` | replay_file, replay_fight, card_effects, card_file, live_odds (`rough_cards`), order_crew |
| `autobattle/order_search.py` | Which order is best: every different order (`different_orders`), rounds that keep fewer orders each time, fresh battles for the ten listed, places shared when they can't be told apart. Knows no fight: it is given a `fight(jobs)` function | order_model |
| `autobattle/order_model.py` | The forecast: from all battles so far, what each minion's place and each pair of neighbours is worth (weighted least squares) | nothing |
| `autobattle/order_fights.py` | One fight with your minions in another order, fought many times -> `Tally`; only your own board changes | replay_fight, duos, order_search (`Tally`) |
| `autobattle/order_crew.py` | The battles spread over helper programs: copies of this program started with `--order-battles` (pickled over pipes, low priority, half the cores, at most 6); fights here when none can start; `best_orders` joins crew and search; `--check-helpers` for the builds | compat, custom, order_fights, order_search |
| `autobattle/order_text.py` | The Best order window's words | odds_text, order_search |
| `autobattle/replay_file.py` | Any replay file (a log, or a saved game record `.json`) -> its fights, each paired with the real result, damage and attack sequence ((game, combat number)) and, for Duos, the four boards; also used by `tools/inbox_check.py` | game_record, game_story, game_log, models |
| `autobattle/game_record.py` | Each finished game saved in the app's own format: `build_record` (from a `StoryReader`: turns, boards, Duos stages, shown odds, anonymous labels), loading back into `Combat` / `DuosCombat` / `Turn` / `GameStory`, `save_record` (atomic, never less, `.bad` aside), `convert_log` (a saved log -> records), `GameRecorder` (the overlay's per-tick saver: game over, next game starts, log closes; no thread, no window), command line. Odds arrive as plain data (`OddsBoard.history`), never by importing live_odds | game_story, game_log, export_game (`choose_log`), log_archive (`GAMES_DIR`), board_now (`Seen`), models, vocabulary |
| `autobattle/replay_fight.py` | One logged fight: both warbands built in a library that is never saved (`ScratchLibrary`), one recorded battle (`play`, `frame_at`), many battles (`simulate`), card text lines, outcome text (possible / NOT SEEN, never odds of the real game) | battle_capture, live, library, log_stats, simulate, card_file, game_log (`Combat`); also `setup_duos` (four warbands of a `DuosCombat`) |
| `autobattle/battle_capture.py` | One battle recorded step by step: boards at every play-by-play line, who attacked whom, shield pops, deaths, summons (`RecordingBattle`). Shared by the replay window and `tools/demo_video.py` | combat, vocabulary |
| `autobattle/gui/minions_tab.py` | Minions list: cards by default or a table ("Show as" switch; the table always holds the selection), filter (`MinionFilter`), add/edit/copy/delete | minion_editor, types_editor, widgets, custom, models, vocabulary, minion_cards_view, card_file, replay_fight (`card_ids_by_name`) |
| `autobattle/minion_cards.py` | The card view without a window: card and grid sizes, which cards a scroll position shows, click and key arithmetic, what a card says (`face`), text cut to fit (`wrap`, `clip`) | card_file (`plain_text`), models, vocabulary |
| `autobattle/gui/minion_cards_view.py` | One canvas that draws only the cards in view (picture through the ArtLoader, name, tier, types, rules text, keywords, attack, health); reports click, key and double-click | minion_cards, art_loader, card_art (kind) |
| `autobattle/history.py` | The Back / Forward list: places visited, new step drops Forward, no repeats, bursts of picks in one group within 2 s are one step, `valid` skips places that are gone, `hush` / `unhush` / `quiet()` for moves the program makes itself. No window, no app names (general; other projects build the same) | nothing |
| `autobattle/gui/navigation.py` | Back and Forward for the main window only: the button bar, the shortcuts (keys from `compat.navigation_keys`), and each tab's part (`Spot`): what a place is (tab + picked minion / player card / warband / Tavern page and Odds minion / log read and game or turn), recording only the person's own moves, showing a place again. Dialogs, the overlay and the battle replay have none | history, compat, widgets |
| `autobattle/gui/minion_editor.py` | The form for one minion | effect_editor, widgets, models |
| `autobattle/gui/effect_editor.py` | The form for one effect | widgets, models |
| `autobattle/gui/window_fit.py` | The one home of the window-size rule: smallest size from content (`fit_window`, `refit`, `keep_fitted`), cut to the screen; `ScrollArea`, `mirror_text` (long content scrolls), `limit_panes` (dividers), `nudge_onto_screen` (overlay), `label_width`. Tests set `FORCED_SCREEN` | tkinter only |
| `autobattle/gui/types_editor.py` | Adding/removing minion types | widgets |
| `autobattle/gui/warbands_tab.py` | Warband list, board, minion picker | import_dialog, minions_tab (`MinionFilter`), widgets, models |
| `autobattle/gui/player_cards_tab.py` | Player card list and the form for one card's effects | effect_editor, widgets, models |
| `autobattle/gui/versions_tab.py` | Game builds, downloading a build's card file, comparing two builds | card_file, widgets |
| `autobattle/gui/import_dialog.py` | Pick a log and a combat, match game cards to minions, import | card_effects, card_file, game_log, importer, live, log_archive, widgets |
| `autobattle/gui/battle_tab.py` | Win odds and one-battle play-by-play (text) | simulate, combat, widgets |
| `autobattle/gui/overlay.py` | The overlay window (`open_overlay`, opened by `app_shell`; a window of the one app): on top, see-through, draggable, not taking focus; once a second reads the log and draws `board_now` as cells (the card picture at a quarter size + name) for your warband, the tavern's minions and spell, and the last opponent; hovering one shows the whole card and its rules text; above them the last 3 combats' simulated odds, one line each (`live_odds`), and under the odds (both views) the "Best order, last fight" link, which opens the Best order window for `OddsBoard.last_fight()` of the followed log; with the setting on, above the warband: the best order of your minions for the newest fight (one-line view: a gain line and the names, always reserved room; full view: a row of cells like the warband's, minions to move marked with "↔"); saves log copies (start, new session, every ~5 min, close) and, through a `GameRecorder`, a game record when a game ends (and when the log changes or closes) | art_loader, odds_worker, board_now, card_art (kinds), card_effects, card_file (text), game_story (`StoryReader`), importer (`find_logs`), game_record, live, live_odds, log_archive (`GAMES_DIR`), log_saver, widgets, auto_order, order_text, best_order_window (`open_order_window`, `is_open`) |
| `autobattle/gui/auto_order.py` | The overlay's own best-order search (setting "Show the best order in the overlay"): one `best_order.Search` at a time on a thread for the newest fight; a new fight, the setting off, an open Best order window or the overlay closing stops it; `state` (working / done / failed) and `answer` read on the window's timer; `order_lines` = the words for the overlay | best_order, order_text |
| `autobattle/gui/odds_worker.py` | The overlay's odds thread: one combat at a time, a newer combat stops the running one (it keeps the numbers so far; a second look at the same combat waits for the first estimate); the window only reads | live_odds |
| `autobattle/live_odds.py` | No-window, no-thread odds for each combat as it happens: `OddsBoard` (last few entries, real results from a `StoryReader`, lines; runs the newest Duos entry again when the reader has a refined fight; keeps `history`, each combat's shown estimates, for the game record), `simulate_entry` (staged 200/1000/3000 runs, a snapshot after each step), `rough_cards` (status file + combat text with no catalog entry), `format_line`. Real results only add "possible" / "NOT SEEN in N runs" | card_effects (status), card_file, replay_fight (`setup_fight`, `setup_duos`, `simulate`), duos, duos_odds, simulate, models |
| `autobattle/gui/art_loader.py` | Card pictures for a window: one worker thread downloads them, the window's timer turns them into images (one file can be drawn at two sizes); a failure is said on stderr with its reason, asked for again after `RETRY_S` (60 s) or `retry_now`, and counted for the replay window's note (`unavailable_note`) | card_art |
| `autobattle/gui/log_saver.py` | Saving log copies on a background thread, one save at a time | log_archive |
| `autobattle/log_archive.py` | Copies of the game's logs in the private saved-logs folder (one setting, `ARCHIVE_DIR`; see DATA_FORMATS) (the game deletes old sessions) and `GAMES_DIR`, the folder of game records; the game's logs plus saved ones, newest first; the user's keep / get-rid-of marks | importer, models |
| `autobattle/gui/widgets.py` | Pop-ups (`Prompts`), `DataError` -> pop-up (`guarded`), tables, number boxes, `open_dialog` | models (for `DataError`) |
| `autobattle/log_stats.py` | A card's base stats and tier as one game's log gives them, where they differ from the card file (`differences`, `patched`: a copy of the fight's minion templates with the log's values, plus lines for the card-data problems list). Pure, no window, no files | models (Minion, via dataclasses) and card_file's `CardInfo` values passed in |
| `autobattle/live.py` | No-window path from game log to odds: following a log as it grows (`LogFollower`), matching a combat's cards, its warbands, its odds (with `log_stats`). For the import window and the overlay. `poll(max_bytes)` reads a big log in pieces | card_effects, game_log, importer, log_stats, models, simulate; `LogFollower(path, reader_class)` takes any `LogReader` subclass |
| `autobattle/card_art.py` | Card pictures by card id: source address, the private `data/card_art/` cache, fetching one (waits; checks it is a PNG; certificates from `compat.tls_context`) | compat, models |
| `autobattle/board_now.py` | Your warband, the tavern's minions and spell, and the last opponent's warband and hero right now, from a `LogReader`'s state (for the overlay) | game_log |
| `autobattle/export_folder.py` | The test-copy folder setting: saved choice (key in `data_folder.json`), else project `inbox/` from source, else `<data folder>/exports`; checks it; the once-only offer in the installed app | data_folder, compat, models |
| `autobattle/export_game.py` | An anonymous, trimmed copy of one saved game log in the test-copy folder (button, or `python -m autobattle.export_game [--out FOLDER]`); a game record `.json` is copied as it is (it holds no names) | game_log, log_archive, export_folder, models |
| `tools/inbox_check.py` | Dev tool: rebuilds and simulates every combat in the files of `inbox/`, compares with what really happened. Nothing depends on it | live, replay_file, replay_fight, duos, duos_odds, card_file, card_effects, simulate, models |
| `tools/demo_video.py` | Dev tool: one seeded battle recorded step by step (`battle_capture.record`), drawn as frames with Pillow, joined by ffmpeg into `demo/battle_demo.mp4`; card ids from private `data/demo_warbands.json`. Nothing depends on it | battle_capture, simulate, vocabulary, card_file, card_effects, library, models; Pillow, ffmpeg |
| `autobattle/tavern.py` | Shop odds (tavern analysis part 1): the pool for a tavern tier and lobby (`build_pool`, plain data in), each card's / a type's chance in one refresh and in N refreshes (exact hypergeometric; hidden copies as an exact mixture), a seeded Monte Carlo (`simulate`) as cross-check, small loaders for the private rules file and card file, and the command line. The maths never reads a file. Patch numbers come from `data/tavern_rules.json`, never from code. Rules and sources: docs/TAVERN_RULES.md | card_file (`DEFAULT_PATH`), models (`DataError`) |
| `autobattle/tavern_odds.py` | Tavern analysis part 3, no window, plain data in: `odds_table` (an `OddsRow` for every minion that can appear: copies, next refresh, within N refreshes, expected refreshes to first sight), `filter_rows` / `sort_rows`, `odds_by_tier` (one minion at tiers 1-6), `odds_by_turn` (gold curve from the rules, free shop + refreshes, settable tier by turn and gold on refreshes), `parse_numbers`, and the texts the Odds page shows (`row_values`, `turn_values`, `OddsContext`). Exact maths from tavern.py (`odds_in_rolls`, `expected_rolls_to_see`, `odds_by_roll`). The command line in tavern.py imports it inside its functions (tavern_odds imports tavern) | tavern, models (`DataError`) |
| `autobattle/tavern_scroll.py` | Tavern analysis part 2, no window: `Feed` makes one simulated shop per refresh, endlessly and seeded (each refresh puts the old shop back and draws `slots` copies from the pool; hidden copies out once; the newest 5000 rows kept in chunks, older dropped), tallies per card and type next to the engine's exact numbers, `resolve_lobby` (5 types, random ones filled in), `rows_in_view` / `needs_more` (scroll arithmetic). Nothing bought or removed between refreshes | tavern |
| `autobattle/gui/tavern_tab.py` | The Tavern tab: settings (tier, 5 lobby types or random, Duos, cards taken, seed), a canvas list of shops that draws only the rows in view and makes more near the bottom, card pictures through the ArtLoader (name tile until/unless they arrive), click a minion or pick a type to watch it, a tally labelled simulated | tavern, tavern_odds, tavern_scroll, tavern_odds_panel, art_loader, card_art (kind), widgets. Two pages: "Shop list" (the canvas) and "Odds" |
| `autobattle/gui/tavern_odds_panel.py` | The Tavern tab's "Odds" page: searchable, sortable table of every minion that can appear (headings sort through `tavern_odds.sort_rows`), N box, and for the picked minion three small tables (by tavern tier, by turn with the assumption fields, by refresh number). Draws only; the tab gives it `context()` (current boxes) and a bad box shows as text on the page | tavern, tavern_odds, widgets |
| `tools/shop_check.py` | Dev tool: reads the files of `inbox/` through a `StoryReader` subclass and prints what the real shops make POSSIBLE (shop sizes by tier, minion tiers shown, types, copies visible); never odds. Nothing depends on it | game_story, game_log, card_file, tavern (`load_rules`) |
| `tools/workspace_logs.py` | The only way a development script gets game logs: files inside the workspace, `inbox/` by default; any other path or a link out of it is refused unread | nothing (used by `tools/inbox_check.py`, `tools/shop_check.py` and the private scripts) |
| `autobattle/duos.py` | Duos team fights (rules checked on one real game except survivors' start of combat; one switch each): `run_duos` chains Battles (`DuosFight`), `DuosStats`, `simulate_duos` (stoppable) | combat, auras, models, vocabulary |
| `autobattle/duos_odds.py` | Plain text for Duos odds: ways to end, overlay line (`short_line`), `outcome_lines` | replay_fight (`SPREAD_SHOWN`) |
| `autobattle/odds_text.py` | The one way shares and average damage are written (two decimals; "0%" / "100%" only when exact; "<0.01%", ">99.99%") | nothing |
| `autobattle/simulate.py` | Running a matchup many times (can be stopped early), the result table | combat |
| `autobattle/combat.py` | One battle: turn order, attacks, deaths (each side keeps its list of dead), when each effect fires. Every method that can set off more effects (`CHAIN_STEPS`) is a step, `<name>_steps` (a generator run by `steps.drive`), plus a plain version of the old name for callers outside a chain; a subclass overrides the step (checked at class creation). `run` scores a program error as `Result.error`, never as a tie | actions, auras, models, steps, vocabulary |
| `autobattle/steps.py` | Runs chains of effects from its own list instead of nested calls (`drive`; `plain` / `stepped` make the plain versions), so a chain hundreds deep never meets Python's recursion limit; order is exactly that of plain calls | nothing |
| `autobattle/auras.py` | Always-on stat bonuses: what each minion gets from auras now, and bringing its stats up to date when the board or the dead list changes | actions (`in_group`), vocabulary |
| `autobattle/actions.py` | What effects do: target rules, each action's runner (`ACTION_RUNNERS`, plain; `ACTION_STEPS`, what the engine runs: the step version of runners that can set off more effects) | custom (for `EffectContext`), models, steps, vocabulary |
| `autobattle/custom.py` | Finding/loading effect files; the `ctx` they get | models, vocabulary |
| `autobattle/example_effects/` | Made-up example effect files (data, not imported by code) | custom's `ctx` only |
| `autobattle/game_story.py` | A whole game turn by turn from `Power.log` (`StoryReader`, a `LogReader`): heroes offered, taverns seen (minions and spell), buys, sells, level-ups, boards, attacks, result; plain text for a game or one turn | board_now (the tavern rules, `Seen`), game_log |
| `autobattle/game_log.py` | Reading combats out of the game's `Power.log` (read only; `LogReader` takes one line at a time); also a `DuosCombat` (four boards, read from the game's board copies, in entering order) for Duos games, and `LogReader.base_stats` (each card's attack / health / tier as new copies are created in this game; kept on every `Combat` / `DuosCombat`), and `LogReader.refined` (the same fights again with the real fight entities' values, read at fight start and when each board enters; the capture stays here because it needs the reader's entity state; the dataclasses could move to a lower module in a later sweep) | models, vocabulary |
| `autobattle/importer.py` | Log folders (guesses, or the folder(s) named in git-ignored `log_folder.local.txt`); a logged combat -> two warbands via `card_ids`; auto-matching | card_file, game_log, models, vocabulary |
| `autobattle/catalog_minions.py` | The card file's Battlegrounds minions as library minions in memory (`library.catalog`, never saved), effects from the catalog; called once by `gui/app.py` after the library loads | card_effects, card_file, card_art, models, vocabulary |
| `autobattle/card_effects.py` | The private effect catalog (effects by game card id) and filling them into library cards; `usable_catalog`: the catalog without the entries this app can't use, and why | card_file, library, models, vocabulary |
| `autobattle/card_file.py` | Reading the private card file; a card -> library minion; per-build card files (download, compare) | compat (`tls_context`), game_log (`LOG_KEYWORDS`), models, vocabulary |
| `autobattle/gui/app_shell.py` | The packaged app's extras around the tabs: menu (File: import card data, open / close the overlay, the auto-open switch; Help: check for updates, Card data problems), missing-data note, bottom bar (status line: card-data problems, i.e. card effects skipped at start-up and cards whose base stats the overlay's game log corrects (`add_card_problems`, from the overlay's `on_problems`), listed from Help in a scrollable window; never a pop-up); owns the overlay and the 5-second look at the game (`root.after`). `main` in app.py builds it; tests pass fakes for every outside action | update_button, updates, card_data_import, paths, widgets, overlay, hearthstone_watch, settings |
| `autobattle/gui/update_button.py` | The "Check for updates" button; the work is in the backend `updates` gives | updates (any backend with the same few methods) |
| `autobattle/entry.py` | Program start for every way of opening the app (source, `run.py`, packaged): window, or a headless flag (`--self-test`, `--apply-update`, `--import-card-data`, `--order-battles`, `--check-helpers`) | selftest, release_install, card_data_import, gui (only when a window is wanted) |
| `autobattle/updates.py` | Which updater this copy uses: packaged app = GitHub Releases (`release_update`), source copy = none (no button) | release_update, compat |
| `autobattle/release_update.py` | Finding, downloading and checking a newer release (public API, no sign-in; network passed in as functions) | web, daily, compat, `__version__` |
| `autobattle/daily.py` | Was something already done within the last day (one stamp file per caller) | nothing |
| `autobattle/card_data_source.py` | Where published card data comes from (client id, owner, repository: empty until they exist) and `set_up()`: may this copy offer updates at all | paths, signature |
| `autobattle/secret_store.py` | One secret in the system's own store (Keychain, Credential Manager, else none); knows nothing of GitHub | compat |
| `autobattle/github_sign_in.py` | Sign-in with a code, renewing, signing out (`Session`); client id, store and web access are handed in; knows nothing of card data | compat, web, models |
| `autobattle/card_data_sync.py` | Fetching the newest published card data and installing it; each expected outcome is one `Result` | card_data_source, card_data_contents, card_data_check, github_sign_in, daily, paths, web, models |
| `autobattle/gui/card_data_window.py` | `CardDataUpdates` (one per run, owned by app_shell: the session, one piece of work at a time, the quiet check, what to show as a plain `View`) and the window that draws it | card_data_source, card_data_sync, github_sign_in, secret_store, compat, paths, widgets |
| `autobattle/web.py` | Which addresses the app may contact (exact GitHub hosts, https, every redirect checked; a token only to the API, and neither a token nor a form ever along a redirect) and opening one | compat, `__version__` |
| `autobattle/release_install.py` | Swapping a downloaded version in place of the running app, in a helper started with `--apply-update`; backup, self-test, roll back on failure; never touches the data folder | compat, selftest |
| `autobattle/selftest.py` | `--self-test`: headless check that a built app is whole (no window; on a Mac, that downloads have certificates) | compat, library, combat, paths |
| `autobattle/compat.py` | The OS differences packaging and updating need (folders, app location, the list of running programs, the Back / Forward shortcut keys, the certificates for every https download: `tls_context`); the rest of the program has no `sys.platform` checks | nothing |
| `autobattle/hearthstone_watch.py` | Is Hearthstone running (`game_running`, `program_names` reads the text `compat.list_programs` gets) and the overlay rule `AutoOverlay` (game starts -> open, quits -> close, hand-closed stays closed, switch off); no window, no timer (the window code calls `check()`) | compat |
| `autobattle/settings.py` | The app's on / off choices in one small file, `settings.json` (`paths.state_path`); `DEFAULTS` is the one list (auto-open the overlay; best order in the overlay, off) | paths |
| `autobattle/paths.py` | ONE setting for the private card data folder, `CARD_DATA_DIR` (env `AUTOBATTLE_CARD_DATA_DIR`; source copy: `data/`; packaged: `card_data` in the user data folder), `missing_text`, `state_path`. Library, card_effects, custom, card_file, tavern, card_art read their folders from here | data_folder |
| `autobattle/data_folder.py` | The user's own data folder (env, git-ignored `data_folder.local.txt`, the saved choice `data_folder.json`, else the OS app-data folder; `save_choice`, `offer_due`, `copy_over`); the leaf `log_archive` and `paths` share | compat |
| `autobattle/card_data_files.py` | The ONE list of the card data's files: published name, place in a card-data folder, words, largest size | nothing |
| `autobattle/app_version.py` | Comparing version numbers | `__version__` |
| `autobattle/signature.py` | Was this signed with the owner's key (RSA-3072, checked with `pow`)? Holds `PUBLIC_KEYS`; can't sign | nothing |
| `autobattle/card_data_contents.py` | Reading a published version's signed contents list; signature first, then "needs a newer app", then the rest | app_version, card_data_files, signature, models |
| `autobattle/card_data_versions.py` | Versions on this computer (`Versions`): install whole or not at all, which one is in use, one step back, clean-up. Takes bytes; no network. Must never import `paths` (paths uses it) | card_data_contents, card_data_files, compat, models |
| `autobattle/card_data_check.py` | The trial load of a card-data folder, strict (`--check-card-data FOLDER`; `problems_apart` runs it as its own program) | the loaders (card_file, card_effects, catalog_minions, tavern, card_art), card_data_files, compat |
| `autobattle/old_names.py` | Catalog names seen so far (`card_names.json`); a name that is gone but still used by a warband comes back in memory, never in `library.json` | card_effects, card_file, models |
| `autobattle/card_data_import.py` | Copy card data from a folder into `CARD_DATA_DIR` (File menu or `--import-card-data`); skips same-size-and-date files, never deletes, never takes `library.json` (the user's own) or effect scripts and says so | paths |
| `tools/public_repo.py`, `release.py`, `push_tests.py`, `publish_check.py`, `ci_status.py`, `make_icon.py` | Dev tools (workspace-only, never shipped; nothing imports them): prepare the public AutoBattle repository's release or `dev-tests` commit (shippable files only, checked by `publish_check`, commits as the no-reply identity, STOP before any push; a new empty repository is handled: the first commit has no parent), read CI results, draw the app icon | autobattle (tests, `make_icon`) |
| `autobattle/library.py` | The saved file; keeping minions, warbands and types consistent; refuses to change or delete (and never saves) `catalog` minions; never writes over a file something else changed | models, vocabulary |
| `autobattle/models.py` | Data shapes, validation, one-line descriptions | vocabulary |
| `autobattle/vocabulary.py` | Every keyword, trigger, action, target and limit | nothing |

Rules that follow from this:
- An access token goes only to api.github.com and a refresh token only to github.com, never along a redirect: `web.py`
  refuses anything else. No token in a message, `repr`, log or file.
- The refresh token works once: it is read, used, replaced and deleted only inside `github_sign_in.Session`, under one
  lock (`github-sign-in.lock` in the OS user folder) that holds for threads and other copies alike. Only GitHub's
  `bad_refresh_token`, or signing out, ends a sign-in.
- `card_data_sync` returns what is expected to go wrong (no internet, no access, signed out) as a `Result`; everything
  else follows the DataError rule.
- Synced card data is data only: `custom.py` never looks for scripts in it, and an effect naming one is refused. Other
  games builds' card files, pictures, scripts and `library.json` always come from `CARD_DATA_DIR`; everything in
  `card_data_files.FILES` is found through `paths.card_data_file`.
- Every random choice an effect makes goes through `Battle.choose`,
  `choose_many` or `distribute` (never `battle.rng` directly), so a replay
  of a logged combat can steer each choice to what the game did and check
  that every logged move was possible. `SteerableRandomTests` guards this.
- `combat.py` and `simulate.py` never read files or ask questions. They take
  a `name -> Minion` dict and two warbands, so a future importer can
  reuse them unchanged.
- Nothing outside `gui/` draws, starts a thread or keeps shared state
  between calls. Waiting on another process is allowed only in `compat`,
  `card_data_check`, `secret_store`, `release_install` and `order_crew` (its caller owns the
  helpers and must close them); window code calls these off the window's thread. A second front end (the overlay, a
  script) uses `live.py` and `board_now.py` and must not need anything from
  `gui/` but its own window and the windows it opens through their one opener (`open_order_window`). Threads live only in `gui/`:
  `art_loader.py`'s picture downloader, `log_saver.py`'s log copier, `odds_worker.py`'s odds thread (it only changes whole `Stats` snapshots on entries, never in place), and
  the log reads and card-file downloads started through
  `widgets.in_background` (which reports every failure); none touches tkinter. One exception: `github_sign_in` renews on
  a thread Python waits for before it ends, so closing the app never loses the new pair.
  None may hold the last reference to a window object either (a widget, Tk variable or
  picture): the thread that frees it would call Tk off the window's thread ("main thread is
  not in main loop"). So `in_background` keeps the work on the main window and lets go of it
  there, and the picture downloader's thread is given only its queues, never the loader.
- `library.py` never runs battles. `Library.scripts` holds the loaded effect
  files so the window can pass them along; they are not saved in the library.
- `actions.py` and `custom.py` reach the battle only through its public
  methods and state (the `battle.` uses in actions.py: e.g. `template`,
  `new_fighter`, `summon_into`, `deal`, `attack_now`, `run_deathrattles`,
  `copy_fighter`, `dead`, `minions`, `rng`), never its `_` methods; runner steps
  yield the `*_steps` versions of those methods. One exception, kept from before:
  a summon's own "any that don't fit" part runs `battle._run_effect_steps`.
  `custom.py` scripts are plain user code: their summon runs its chain with a
  nested `drive` (only custom effects can deepen Python's stack).
- All user-facing failures are raised as `models.DataError`; button actions
  wrapped in `guarded` show them as a pop-up. Any other exception is a bug and
  `app.main` shows it in an "Unexpected error" pop-up. Exception (R57, owner's request): a bug
  inside one simulated battle does not stop the run; `Battle.run` ends that battle
  with `Result.error`, `Stats.errors` / `DuosStats.errors` count it outside the odds,
  and the result text, the Battle tab and the overlay line say so (never a tie).
- Window parts never call `messagebox` or `Toplevel` directly: pop-ups go
  through `Prompts`, new windows through the `dialog` argument. Tests replace
  both, so the window tests never show anything.

Tests (`tests/`): `test_combat.py` (rules), `test_effects.py` (triggers,
targets, actions, effect files), `test_library.py` (file,
consistency, vocabulary/engine agreement, simulate), `test_import.py` (log
reading and import, on a made-up log), `test_overlay.py` (board and tavern
now, reading in pieces, the overlay in the hidden window), `test_gui.py` (each tab
and form, in one hidden window). `tests/helpers.py` holds the shared
builders, `FakePrompts`, and the shared hidden window.

"Working" means: the test command in `CLAUDE.md` passes.
