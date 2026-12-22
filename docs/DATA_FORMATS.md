# Data formats

## `data/library.json`
The only saved file. Written whole after every change in the window
(`Library.save`), read once at start (`Library.load`). A missing file means
a fresh library. The shapes are defined in `autobattle/models.py`. File > Import card data never copies or replaces it.
Only one open copy of the app works on a library (a lock in `app-state/open-<checksum of its path>.lock`,
`gui/app.py` `only_copy`). `Library.save` also compares the file with what this copy last read or wrote: changed by
anything else, it stays as it is and this copy saves to `library (other copy <n>).json` beside it from then on. That
counts as saved: no error, the window says where (`Library.on_aside`).
The `data/` folder is tracked in the private workspace repo (backup) but is
private: never in a public release (see CLAUDE.md, "Private material").
Saved game logs are the exception: they are not in `data/` (below).
The file holds only the user's own (custom) minions. The card catalog's minions (every Battlegrounds
minion in the card file, `catalog_minions.py`) are made in memory at start, never written here:
`Library.save` skips every name in `library.catalog` and the `card_ids` that point at them. Warbands
may use them by name (names are the card's name, with " (golden)" for golden cards, and the card id
added when two catalog cards share a name or a custom minion has it). A custom copy is a normal entry.

```json
{
  "types": ["Beast", "Mech"],
  "minions": [
    {
      "name": "Nest", "tier": 2, "attack": 0, "health": 2,
      "types": ["Beast"],
      "keywords": ["taunt"],
      "effects": [
        {"trigger": "deathrattle", "action": "summon", "minion": "Tok", "count": 2}
      ]
    }
  ],
  "warbands": [
    {"name": "Left", "tier": 3,
     "slots": [{"minion": "Nest", "attack": 4, "health": 5},
               {"minion": "Tok", "attack": null, "health": null, "keywords": null,
                "attached": [{"card": "GAME_ENCHANT_ID", "name": "Shown name",
                              "count": 2, "values": [2, 1]}]}],
     "hand": [{"minion": "Tok", "attack": 3, "health": 3, "keywords": [], "attached": null}],
     "extras": [{"card": "GAME_POWER_ID", "name": "Shown name", "kind": "Hero power",
                 "values": [3, 0]}]}
  ],
  "card_ids": {"GAME_CARD_ID": "Nest"},
  "player_cards": [{"name": "Shown name", "kind": "hero_power", "effects": [
      {"trigger": "start_of_combat", "action": "buff", "target": "all_friends",
       "attack": 1, "health": 1, "counters": {"attack": 1}}]}],
  "player_card_ids": {"GAME_POWER_ID": "Shown name"}
}
```

- Names are the keys: minion and warband names are unique, and warbands and
  summon effects refer to minions by name. Renames are followed through by
  `Library.put_minion`.
- A slot's `attack`/`health`/`keywords` replace the minion's own when not null
  (imported boards set all three). `keywords` may be missing in older files.
- A minion's `pool` (true/false): in the shop pool, so random summons may
  pick it. Minions made from the card file copy the file's pool flag (tokens
  and golden copies: false). Missing in older files: true.
- `build`: the game version an imported warband came from; left out for
  hand-made warbands and in older files.
- `gems`: `[attack, health]` extra each gem gives that player this game (on
  top of +1/+1); left out when there is none.
- `spell_bonus`: `[attack, health]` extra that player's tavern spells give
  this game (log tags TAVERN_SPELL_ATTACK/HEALTH_INCREASE); left out when none.
- `hero_health`, `hero_damage`: the hero's health left (armor not counted) and
  the damage it has taken this game, read from the hero's HEALTH, DAMAGE and
  ARMOR tags on import; left out when unknown (hand-made warbands, older
  files: damage counts as 0, health as unknown). Read by `aura_per_hero_damage`
  and `aura_hero_low`.
- `hand` (up to 10 slots), `extras` (player-owned cards: hero powers, trinkets,
  anomalies, quest rewards, hidden rules/secrets, spells played before
  combat, player enchantments) and a
  slot's `attached` come from board import. In battle, hand minions never
  fight but their stats and "if this is in your hand" effects count; extras
  and attached cards act when linked to a library player card. `values` are the card's counters from the log
  (`TAG_SCRIPT_DATA_NUM_1/2/3`; the third only when used); `count` is how many identical copies were
  attached. All three may be missing in older files. An attached entry may
  have `copies`: a library minion whose deathrattles the minion carries
  (set on import, see the effect catalog's `copies_deathrattle_of`). An `extras` entry with
  `player_card` (a library player card name) takes part in battle; `kind`
  is a key of `vocabulary.PLAYER_CARD_KINDS` (older files used the label,
  converted on load). A slot may also have `values` (its counters).
- `player_cards`: name, `kind`, `effects` (same shape as minion effects,
  limited to `vocabulary.PLAYER_TRIGGERS`, no minion-only targets, except
  kind `attached`, which may use any). A slot's `attached` entry may also
  have `player_card`, linking it to an `attached` player card.
  `player_card_ids`: game card id -> player card name. Both missing in
  older files.
- `card_ids`: game card id -> minion name, filled in by board import. Renames
  follow; deleting a minion forgets its card ids. Missing in older files.
- Every effect: `trigger`, `action`; optional `per_type: true` (repeat once
  per minion type among your living minions); optional `times` (repeat count, left out
  when 1); `avenge` (the X) when the trigger is `avenge`; optional
  `avenge_counter` (1, 2 or 3: the deaths still needed come from that counter,
  e.g. a mission's "7 left"; X when the counter is missing or 0); optional `counters`
  (field -> 1, 2 or 3: add the owner's counter to that number; fields per action
  in `vocabulary.COUNTER_FIELDS`); optional `logged_amount: true` beside `counters` (app 0.1.9 on):
  when the owner carries counters read from the game log, the counter REPLACES the number (the game's
  current amount; card data may be from before a patch), else the number stands; older apps refuse an
  effect with it, so catalog entries put it in `newer_effects` only. Catalog effects can reach `library.json`
  (`apply_catalog` fills matched minions, which are saved), so a library saved by 0.1.9 may hold it and an
  older app then refuses that file: tolerated, as with the R89 fields (apps update forward only); optional `plus_stat` (same fields ->
  "attack", "health", "max_attack" or "max_health": add the owner's own stat,
  ("twice_attack" / "twice_health": twice the owner's stat, i.e. "triple it" when added to the stat itself),
  now or its highest this combat; "hand_attack" or "hand_health": add the
  total of the minions in the owner's hand; "hand_max_attack": the attack of
  the hand's single highest-attack minion; "event_attack" or "event_health":
  the stats of the minion that set it off; "event_amount": the damage a shield
  blocked or the damage past a kill; "left_attack": the attack of the minion
  to the owner's left; "gained_attack" or "gained_health": what a
  "whenever this gains stats" effect just gained; "deity_attack" or
  "deity_health": the stats the hidden rule's Deity wakes with; buff only:
  "target_attack", "target_half_attack" (rounded down), "target_health":
  each target's own stat); optional `at_least` (only with trigger
  `reaches_attack`, required there: the Attack that sets it off when crossed);
  optional `each_excess: true` (only with trigger `excess_summon`: fire once for each minion that
  did not fit instead of once per summoning effect);
  optional `first: true` (only with trigger `start_of_combat`: runs before the minions' Start of Combat, its deaths
  handled right after; app 0.1.11 on);
  optional `limit` (most runs each combat,
  left out when there is none); optional `event_trigger` (a trigger: only
  minions with an effect on it set the effect off, e.g. "a friendly Rally
  minion attacks"; same triggers as `event_type`); optional `event_type` (a minion type, or a
  minion name: only friendly minions of it set the effect off; only for the triggers in
  `vocabulary.EVENT_TYPE_TRIGGERS`).
- Effect fields by action (the full list lives in `vocabulary.ACTION_FIELDS`;
  a field an action does not take, a misspelt one included, is refused when
  the effect is saved, never ignored):
  - `summon`: `minion`, `count` (1 to `MAX_SUMMON`, 100: a golden card may say "summon ten"; the board holds 7, so
    extras are not placed: `overflow` runs once per extra, "would summon an excess minion" triggers fire once
    for the whole summon (per extra with `each_excess`); same limit for the other summon actions), optional `keep_keywords: true` (they get this
    minion's bonus keywords), optional `attack`/`health` (their stats; left
    out = the card's own), optional `only_one: true` (skipped while one is on
    the board), optional `except_summoned: true` (avenge only: its own
    summons' deaths don't count), optional `overflow` (one whole effect,
    run once for each that does not fit; may not be a `grant`), optional
    `discard_hand: N` (only if the hand has N cards; the right-most N leave it first)
  - `buff`: `target`, `attack`, `health`, optional `type` (only that minion type),
    optional `with_keyword` (a keyword: only friendly minions that have it),
    optional `tier_parity` (`odd` or `even`: only friendly minions of such a tier)
  - `give_keyword`: `target`, `keyword` (or `random_bonus_keyword`), optional `type`
  - `remove_keywords`: `target`, optional `keywords` (a list: only these; left out: every bonus keyword)
  - `destroy`: `target`, optional `return_copy: true` (once its side has
    space, an exact copy comes back where it stood) or `return_after_last:
    true` (the copies come back together once its side has no minion left;
    not both). Target `leftmost_friends` = the 3 leftmost friendly minions
  - `get_random`: `count`, optional `type`: random shop-pool minions into
    the owner's hand (while it has room); the card remembers them
  - `get_cards`: `count` (other cards; they only set off `card_to_hand`)
  - `summon_from_hand`: `count`, `pick` (`highest_attack`, `highest_health`,
    `random`, or `got_by_this`: only the ones this card's `get_random` got),
    optional `type`, optional `attack`/`health` (added to each chosen hand
    minion first); copies are summoned, the hand keeps the originals
  - `summon_dead`: `count`, optional `type` (the first friendly minions of
    that type that died this combat, with the highest stats each had; a
    player card's woken minion does not count); `plain: true`: the card's
    own stats instead
  - `summon_copy`: `target` (friendly), optional `type`, optional
    `attack`/`health` (the copy's stats instead of the original's). With
    `previous_targets`, a target that has died since (e.g. destroyed by
    this card) is copied as it was, placed where this effect summons
  - `attack_now`: `target` (friendly minions; each makes an extra attack now)
  - `grow_counter`: `counter` (1-3), `amount` (added to the owner's counter)
  - `summon` may have `attacks_now: true` (each newcomer attacks right away)
  - `summon_random`: `count`, optional `type`, `with_deathrattle: true`,
    `own_tier: true` (random library minions marked `pool`)
  - `damage`: `target`, `amount`
  - `play_gem`: `target`, optional `type` (the gem's size is the player's)
  - `gem_bonus`: `attack`, `health` (added to every later gem this combat)
  - `spell_bonus`: `attack`, `health` (added to every later effect marked `tavern_spell` this combat)
  - `game_buff`: `group` (a minion type, a minion name, or `every minion`), `attack`, `health`;
    optional `tavern_spell: true` (adds the tavern spell bonus);
    optional `pool_only: true` (only minions summoned later get it; used with
    trigger `game_so_far` for a total read from the log)
  - `summon_combined`: `parts` (two or more library minion names),
    `count`, optional `also_get: true`; named "<card part> + <other part>"
  - `split_stats`: `target`, optional `type`: each point of the owner's
    attack, then health, goes to one random target; the owner keeps its own
  - `trigger_battlecries`: `target` (runs their `battlecry` effects where
    they stand; a battlecry never runs in combat otherwise)
  - `trigger_deathrattles`: `target` (runs their deathrattles; they stay);
    `times` repeats it. Targets `random_adjacent_deathrattle_friend` / `adjacent_deathrattle_friends`:
    the owner's neighbours (for a deathrattle, the minions that stood next to it) that have a deathrattle
    and are not copies of the owner's own card; the random one is picked once and kept for the extra
    runs of the same deathrattle
  - `grant`: `target`, optional `type`, `effect` (one whole effect, as in
    this list, given to each target; it may not itself be a `grant`)
  - `set_health`: `target` (an enemy or event target, as for `damage`), `amount` (the new health)
  - `buff` may have `tavern_spell: true` (adds the warband's `spell_bonus`)
    and `plus_stat` `target_attack`/`target_health` (each target's own stat)
  - `all_types` (no fields; trigger `always`): the minion has every minion type (app 0.1.11 on)
  - `extra_deathrattles` / `extra_battlecries`: `count` (only with trigger `always`, which goes
    with nothing else but these, `all_types` and the aura actions: `aura_attack`, `aura_per_dead`, `aura_per_hero_damage`, `aura_hero_low`).
    A player card may own either of these two and `aura_attack`
  - `copy_deathrattles`: `count`: the owner gains the deathrattles of the
    first `count` other friendly deathrattle minions, left to right, except
    copies of its own card
  - `become_copy`: nothing else: the owner turns into an exact copy of the
    minion to its left
  - `give_keyword` with keyword `divine_shield` may add `extra_hits`: N (a
    minion that already has a shield gets one that takes N more hits)
  - `aura_attack`: `attack` (0 if only health), optional `health` (missing =
    0; not both 0), `type` and `max_tier` (trigger `always`): the side's other minions
    (of that type, of that tier or lower) have +attack/+health while this is on the board.
    A player card may own one (trigger `always`)
  - `aura_per_dead`: `attack` and `health` (one may be 0), optional `group`
    (a type or minion name; missing = any minion) (trigger `always`): this
    minion has +attack/+health for each friendly minion of the group that
    died this combat
  - `aura_per_hero_damage`: `attack` and `health` (one may be 0) (trigger
    `always`): this minion has them for each damage the warband's hero has taken
  - `aura_hero_low`: `attack`, `health` (one may be 0), `at_most` (trigger
    `always`): this minion has them while the warband's hero health is `at_most` or less
  - `gain_deathrattles`: nothing else (use with trigger `friend_dies`: the
    owner gains the dead minion's deathrattles)
  - `custom`: `script` (an effect file name; see docs/CUSTOM_EFFECTS.md)
- Allowed keyword, trigger, action and target words: `autobattle/vocabulary.py`.

## Effect catalog: `data/effects/card_effects.json` (private)
Effects written for real game cards, by card id; Phase 3 of the roadmap
fills it. Made-up example of the shape:
```json
{"cards": {
  "GAME_CARD_ID": [
    {"trigger": "deathrattle", "action": "summon", "minion_card": "OTHER_CARD_ID", "count": 2}
  ]
}}
```
An entry is a list of effects, or `{"effects": [...], "keywords": [...]}`
for keywords the game log has no tag for (e.g. cleave); keywords are only
ever added. Effects are in the library format, except that a summon names
its minion by game card id (`minion_card`). When a combat is picked in the
import window, every library minion or player card matched to a catalog id
that has no effects yet gets them (summoned cards are created from the card
file if needed). Cards that already have effects are never changed.
A player card that varies by what it makes (the log names the made card by
number, `BACON_EVOLUTION_CARD_ID`; e.g. which minion a hidden rule awakens)
is imported as `<card id>/<made card id>` and named "<card>: <made card>",
one library player card per variant. Its catalog entry is keyed the same
way; without one, the plain card id's entry is used.
Avenge summons may set `except_summoned: true` (its own summons' deaths
don't count). Any summon may set `only_one: true` (skipped while a minion
of that name is already on its side; an avenge summon also stops counting
deaths meanwhile). An
entry may hold `"newer_effects"` beside `"effects"`: an app that can run the newer ones uses them, else the plain
ones (apps up to 0.1.7 read only `"effects"`; 0.1.8 refuses `logged_amount` and so uses them too; up to 0.1.10
refuse `all_types` and `first`). These also reach `library.json` through card data import; an older app refuses a
library that holds them, as with `logged_amount`, so a card doesn't lose its effect in an older app. An
attached card's entry may add `"copies_deathrattle_of": N` (1-3): the card
carries a copy of another minion's deathrattles, that minion named by card
number in its value N. Import makes the copied minion from the card file
and the carrying minion gets its deathrattles in battle. A
`summon_combined` effect in the catalog names its parts by card id in
`parts_cards` (a list); import makes them from the card file and fills
`parts`. A card
the catalog leaves out behaves as before (stats and keywords only).

## `data/cards/` (private)
- `cards.json`: the community card file (HearthstoneJSON, every card's name,
  tier, stats, types, mechanics and rules text). Downloaded 2026-12-13 from
  `https://api.hearthstonejson.com/v1/latest/enUS/cards.json`; download it
  again after a game patch. The file does not say its build. This one holds the 2026-12-10 patch,
  which kept build number 258741: `builds/258741.json` is the file from BEFORE it.
- `builds/<build>.json`: the same card file for one game version, from
  `https://api.hearthstonejson.com/v1/<build>/enUS/cards.json` (the Game
  versions tab downloads it; the site refuses Python's default user agent,
  so the app sends its own name). Compared cards: those with a tier or in
  the Battlegrounds set.
- `count_log_cards.py` -> `log_counts.json`: how often each card is in play,
  and acting, in the combats in the owner's logs.
- `classify_cards.py` -> `card_features.csv`, `CARD_ROADMAP.md`: each card
  sorted by which engine features it needs (see ROADMAP "Every card in combat").
Run both from the project folder after new games or a new card file.
The app reads `cards.json` itself (`autobattle/card_file.py`): board import
creates any unmatched minion from it (name, tier, base stats, types,
keywords; golden cards get " (golden)" added), and a player card (no effects)
for any player-owned card that has rules text, and for any attached card
whose text acts in combat (`card_file.ACTS_IN_COMBAT`). No file: cards are matched by
hand, as before.

## Published card data: a version (made by the owner's publishing tool, read by the installed app; nothing is published yet)
Files: `card_data_files.FILES` (cards.json packed with gzip, card_effects.json, status.json, tavern_rules.json,
golden_to_normal.json) plus `contents.signed`: first line the RSA-3072 signature in hex (PKCS #1 v1.5, SHA-256, over
`signature.PURPOSE` + the rest of the file), then JSON: `schema` (1), `version` (counts up, never reused), `date`,
`game_build`, `needs_app`, `news` (lines), `files` (published name -> `size`, `sha256`, `blob` = git id, `full_size`,
`full_sha256` = unpacked). Anything missing, extra or odd: refused (`card_data_contents.py`).
On the computer: `<OS user folder>/card-data-versions/` (never the chosen data folder): `<version>/` (the files unpacked,
in the places of a card-data folder, plus `contents.signed`), `state.json` (`active`, `previous`, `highest` = newest ever
used here, `refused` = version -> the app version it didn't load in), `lock`. Signature and checksums are checked at every
start. A bad version is withdrawn by publishing older data under the next number, then the corrected data under the one
after: an app never takes a number at or below `highest`. The same number is taken again only to repair the damaged active version. It can all be fetched again: nothing of the user's is in it.

## The sign-in for card-data updates
Never in a file: one entry named "Autobattler Helper card data" (account "github") in the Mac Keychain or the Windows
Credential Manager, base64 of JSON `access`, `access_until` (seconds since 1970, or null), `renew` (or null).
Elsewhere only in memory. `app-state/card_data_check.json`: `last` = when GitHub last answered a look for card data.

## Old minion names: `card_names.json` (user data folder, `app-state/`, made by the program)
Every catalog name seen so far -> `card` (`CardInfo` fields, rules text left empty) and `effects` (its effect catalog
entry or null). Names are only ever added or brought up to date (`old_names.py`); fields this app doesn't know are passed
over. `CardInfo` gained `bg_set` and `bg_linked` (R118: a card in the Battlegrounds set, or one the game links to a
Battlegrounds or golden copy); older files lack them and read as false. Damaged: set aside as `.bad`, `.bad2`, ... and begun again.

## App settings: `settings.json` (user data folder, `app-state/`, made by the program)
One small JSON object of the app's on / off choices, written by `autobattle/settings.py` (whole file
swapped in at once). Today: `{"auto_open_overlay": true}` (open the overlay when Hearthstone starts;
default true). A missing, unreadable or wrong-typed file gives the defaults; unknown names are
ignored. Never committed, never shipped.

## `data/card_art/` (private, made by the program)
Card pictures for the overlay, fetched while it runs from HearthstoneJSON's
art site (`autobattle/card_art.py` `SOURCES`) and kept here so each is
fetched once: `card/<card id>.png` (the whole Battlegrounds card, 256 x
388; drawn at a quarter size in the overlay's cells and full size on
hover). PNG because tkinter shows it without extra
packages; the source's plain art is JPEG only. Delete the folder to fetch
again. About 150 KB per card (checked 2026-12-10).
`golden_to_normal.json` (written by `tools/fetch_all_art`): golden ids without "_G" -> normal card.
Count what the app finds, with no network: `python3 -m tools.fetch_all_art --check [--folder CARD_DATA]`
(2026-12-11, source and an import into a fresh folder alike: 2,866 of 2,874 Battlegrounds minions, golden
ones included; the 8 left are test / skin / token cards and one golden-only id, all 404 on the art site).
Card-data import copies the whole folder, `tile/` included.

## Saved logs folder (private user data, made by the program)
Where: ONE setting, `ARCHIVE_DIR` in `autobattle/log_archive.py`; env
`AUTOBATTLE_LOGS_DIR` overrides it (tests point it at a scratch folder).
Without the env: `<data folder>/logs/`. The data folder, in order: the one line in
`data_folder.local.txt` (project root, git-ignored, never shipped; source copy only), else
the folder saved by File > Choose data folder... (`data_folder.json`, `{"data_folder": path,
"offered_for": path}`, in the OS user folder `Autobattler Helper`, never inside the data folder),
else the OS app-data folder. `offered_for` records that the one-time copy offer for that folder was made.
Copies of the game's logs: `<session folder>/Power.log`, the same name as
in the game's own Logs folder (`autobattle/log_archive.py`). The game
deletes its oldest session folders when it starts (seen 2026-12-10), so
these copies are the only ones left of older games. A copy is brought up
to date by adding what it lacks; it keeps the log's file time.

`decisions.json`: `{"<session folder>": "keep" | "drop"}`, set from the
Game replay tab's Keep / Get rid of buttons. A session not in it is
undecided; nothing is marked automatically. A "drop" session is not
copied again; its copy is deleted only by "Delete 'get rid of' copies"
(after a yes), and the game's own file is never touched.

## Exporting a game for testing (the test-copy folder)
One file per saved game log: `<date>_<id>.log` (the log's last-written day; id = first 6
hex of the sha1 of its session folder name, so exporting again replaces it). Same line
format as the game's `Power.log`, so `game_log`, `game_story`, `importer` and the replay
tools read it unchanged. Kept: `GameState.DebugPrintPower()` lines while a Battlegrounds
game is on, and the `BuildNumber`, `GameType` and `PlayerName` lines. Dropped:
`PowerTaskList` repeats, options, other game modes. Card names seen only in dropped lines
are lost (the card file names them). Replaced: each player name / BattleTag (and the
part before `#`, which event lines use) by `Player<N>`; `GameAccountId=[hi=X lo=Y]` by
`hi=1 lo=0` when X is not 0, else `hi=0 lo=0` (the reader only asks whether it is 0). Not
done: card names, hero names, timestamps and ids of the game stay. The copy is refused if a
name shorter than 4 letters still stands as a whole word after replacing.
Where it goes (`autobattle/export_folder.py`): the folder chosen with File > "Choose test-copy folder..."
(key `test_copy_folder` in `data_folder.json`, the OS user folder, next to the data folder choice); else, from
source, the project's own git-ignored `inbox/` (real data: never committed, never in tests or releases;
`tools/inbox_check.py` reads it); else, in the installed app, `<data folder>/exports/` (it cannot know where the
project is; the first "Save a test copy" offers once to pick a folder, `test_copy_offered`). A chosen folder must
exist and be writable (a missing or unwritable one is reported, never re-made); a default one is made on first use.
`python3 -m autobattle.export_game --out FOLDER` uses FOLDER instead (same checks).

## Game record (`<data folder>/games/`, private user data, made by the program)
Where: ONE setting, `GAMES_DIR` in `autobattle/log_archive.py` (`<data folder>/games/`, next to `logs/` and
`exports/`; tests pass their own folder). One compact JSON file per game: `<session>_g<N>.json` (session = the log's
folder name, N = the game's number in that log). Written by `autobattle/game_record.py` when the game-over line
(`TAG_CHANGE Entity=GameEntity tag=STATE value=COMPLETE`, once per game, CHECKED on 6 real games) is read, by the
overlay while it follows a log, or on demand from a saved log (Game replay tab "Save game records", or
`python3 -m autobattle.game_record [session or file] [--all] [--list]`). Never committed or shipped. Also by `autobattle/game_sweep.py`: at app start and every ~5 minutes it goes over ALL logs (the game's and the saved copies) and saves each game; `games/read_logs.state` (JSON, session -> [log size when last read, record version it was read into]; a bare size, written by earlier versions, counts as version 2) stops a log being read twice; a log read into an older record version is read once more, so every old game whose log is kept is upgraded without a click; a log written in the last 2 minutes is left to the overlay, a session marked "get rid of" is skipped. Games whose log is gone stay in their old version.

Rules: written whole through a temp file (flushed to disk, read back and checked) and `os.replace`. A new record never replaces one holding more:
compared as (complete, number of fights, fight-start stages + shown estimates, number of turns); a tie is
rewritten; the older record's shown estimates are carried into the new one. An unreadable file is moved aside
as `.bad` (`.bad-2`, ... if that name is taken; never over another); a newer-version file is left alone. A file of another session/game is an error. An older-version file
this program reads (version 1 or 2) is replaced by a newer record only after a byte-checked copy of it is kept as
`<session>_g<N>.v<old version>` (not `.json`, so the replay list does not show it twice). The copy is made from
the bytes the comparison used, through a temp file read back and compared, then renamed; a copy of that name that
holds something else is never overwritten: the next free `.v<old version>-2`, `-3`, ... is used; nothing is saved if
the copy fails. Every write of a record happens under its lock file `<name>.json.lock` (exclusive create, holding its owner's mark; a
second copy of the app waits up to 5 s, then leaves it for a later try; a lock older than 60 s, left by a program
that stopped, is taken over), and the switch happens only if the file still holds the bytes read (else nothing is
switched). A stop at any step leaves the old record readable; a full disk or a failed check leaves it as it was and
the problem is shown in the main window's red notice line (copyable); the old record's `lobby_types` are carried over when the new one has none. Compare before
switching (stored data is never lost in a conversion): every value the older
record held must come back the same in the new one (compared as saved; only `version` may change, new fields
may be added); if any differs, the old record stays and the new one is written beside it as
`<session>_g<N>.v<new version>-differs`, and the first differing places are printed. While any `-differs`
file is in the games folder, every sweep says so in plain words in the main window's notice line (how many games,
that the old ones are unchanged and still open, and where the new readings are). Checked on all 22 inbox
games (version 2 saved by the previous program, then upgraded): none differed. Saved games are upgraded by the
background sweep (above) and on demand ("Save game records" on the log, or the command line).
A record's `stream` (null when the overlay saved it, which keeps no lines; an existing one is carried over) is
carried into a newer record that lacks it.
A game that never ends (crash, disconnect) is saved with `"complete": false` when the next game starts or the
log closes. Built only from the existing readers (`StoryReader` = `LogReader` + turns); loading gives back the
same `Combat`, `DuosCombat` and `Turn` objects (`replay_file.read_replay` and the replay tab read a `.json`
like a log; checked: all 14 games of the two inbox logs give identical fights and stories, 81 fights, and the
inbox check lines are the same from records as from logs).

Fields (version 3; this program reads versions 1, 2 and 3 and refuses a newer one; app 0.1.21 and older
read only version 1, 0.1.22 only 1 and 2, and leave a newer file alone):
- `format` "autobattler-game-record", `version` (3), `session`, `game`, `complete`, `mode` ("solo" / "duos"),
  `build`, `hero` (card id), `hero_name`, `hero_options` (names), `placement` (PLAYER_LEADERBOARD_PLACE of your
  hero at game over, 0 if not logged; UNCHECKED meaning), `anomaly` (card id of an anomaly on your side, "" if
  none; UNCHECKED: no inbox game had one), `lobby_types` + `lobby_types_inferred` true (the single-type
  minions the shops showed, from the card file; the game does not write the lobby, TAVERN_RULES 3.6; [] without
  the card file), `players` ([{label, role, hero}]: "You", and in Duos your teammate as "Player<number>", the
  log's player number), `names` (card id -> name as the log showed it).
- Records made before fights with an empty board were read lack those fights in `combats`; the numbers of the others are
  the same (every combat was always counted), so old and new records are read alike.
- `turns`: one per turn (empty trailing ones dropped): `number`, `tier`, `taverns` (each shop seen: [name, card
  id] rows), `tavern_spells`, `bought`, `sold`, `levelled_to`, `refreshes`, `warband` / `opponent_warband`
  ([name, card id, attack, health] rows as the fight began), `opponent` (hero name), `attacks` ([attacker row,
  defender row, "you"/"opponent"]), `result` ("won" / "lost" / "tie" / ""), `damage`, `combat_number`;
  version 2 adds (version-1 turns load with the defaults): `lobby` (every player as this turn's fight began,
  ordered by place: [player number, hero card id, hero name, hero power card number (dbfId; 0 = not logged),
  health left (armor not counted), armor, tavern tier, leaderboard place, triples, role "you" / "teammate" / ""];
  default []), `opponent_player` (the log's number of the player fought; default 0), `refresh_log` (one
  [gold before the refresh or null, your tavern tier] per counted refresh; default []). Rows are lists in this
  fixed order; a later column goes at the end.
  Version 3 adds (`autobattle/turn_events.py`; older turns load with empty ones, meaning "recorded before
  version 3"): `events` (every step of your shop phase in order, as objects: `t` the log line's time, `kind`
  (buy, buy_spell, sell, refresh, level, freeze, hero_power, play (a card from hand: minion, spell, triple
  reward), move (board rearranged), power (any other top-level game block, e.g. the damage-cap update), shop (a
  new shop shown)), `block` (PLAY / MOVE_MINION / POWER), `card` and `id` (the acting card), `from` and `to`
  ([zone, position] before and after; for buy / sell the bought or sold card's), `target` ([id, card id] or
  null: spell and battlecry targets, the bought or sold card), `sub` (the option picked, -1 none), `gold`
  ([before, after]; null where the log had not said), `made` ([id, card id, zone, position] of every card the
  step put in your hand or on your board: golden copies, Discover picks, tokens), `board` / `hand` ([id, card
  id, attack, health] after the step). A `shop` row has `why` (turn / refresh / other), `minions` and `spells`
  (each the full fight-minion state below plus `id`, `pos`, `frozen`, `cost`, `golden`, `type`) and `gold`.
  One refresh click can write more than one refresh row (one per block the game wrote); a step the log never
  ended is closed when the fight begins), `start` and `end` (at the turn's first shop and as the fight
  begins: `t`, `gold`, `board` and `hand` in full (fight-minion state plus `id`, `golden`, `type`), `player`
  (every tag of your player: the game-wide counters such as cards, minions and spells played, gold spent,
  free refreshes) and `hero` (every tag of your hero)). Top-level: `stream` ({`file`, `lines`, `sha256` of
  the uncompressed text, `saved`, `why`} or null).
- The game's every line (`autobattle/game_stream.py`): `<session>_g<N>.log.gz` beside the record, a
  gzip of plain Power.log lines (every line kind, cosmetic and option/choice lines included; player names
  replaced as in a test copy; a line still holding a name or a BattleTag-like text stops this file, not the
  record, and `stream.why` says so). Written before the record; never shrunk (a file holding as many lines or
  more is kept). Only `convert_log` (sweep, "Save game records", command line) writes it. Size on the 22
  inbox games (test copies, so GameState lines only): 14.5 MB of streams, records 6.2 MB (about 280 KB per
  game, before version 3 about 100 KB); a full raw log's stream is bigger (UNCHECKED: no raw log here).
- A new field gets a default. A new `version` (as R141's 2) needs `game_record.READS` to keep every older version
  it can load, or those records would be set aside as `.bad`. Apps from R86 on skip fields they don't know;
  earlier apps can't read a record that has one.
- `combats`: one per fight: `game`, `number`, `time`, `build`, `teams_unread`, `you` and `opponent` (the logged
  side: `tier`, `hero_card`, `minions` / `hand` ({card_id, attack, health, keywords, tier, values, attached
  [{card, count, values}] = enchantments incl. Dark Gifts, parts, creation}), `player_cards`, hero health /
  armor / damage, `gems`, `spell_bonus`), `base_stats` (R57: card id -> [attack, health, tier] as the game
  created new copies of it so far, only cards seen at least twice with one value; older records lack it = {}), `damage_cap` (R86: the most damage
  this fight can deal; null = no limit, or not known, as in older records), `duos` (null, or {`start`: the DuosCombat from the start copies with
  its four boards in entering order, player numbers and order flags; `stages`: the same fight again for each
  real-fight-start / board-in reading, R35}), `shown_odds` (null, or {"first" / "fight start" / "board in":
  {runs, win, tie, loss, duos}}: the simulator's own percentages, two decimals (one in records made before 2026-12-13; both read alike), as the overlay showed them; only a record made
  while the overlay ran has them; never a verdict, KNOWLEDGE.md binding rule).
- Personal data: no player names, BattleTags or account numbers are written. A name the log tied to a card by
  mistake (any player name seen in the log or its short form) is replaced by the card id; a `name#digits`
  text anywhere stops the save. NOT checked against a log with real names beyond the made-up tests (the
  inbox logs are already anonymised): same caution as the test copy.
Test copy of a record = the same file copied to `exports/` (already anonymous; refused if a BattleTag-like text
is in it). A record can be put in `inbox/` like a test copy (`tools/inbox_check` reads it; `tools/shop_check`
and the private `replay_inbox.py` still read `.log` files only). Size: 13 to 317 KB per game on the inbox games
in version 2; 21 to 666 KB in version 3.

## Turn replay results (`<data folder>/turn-replays/<record name>`, private user data, dev only; R152 part 4)
Written by `autobattle/dev_only/turn_search.py` (File > "Search other plays of a game..." in dev mode). JSON:
`{"version": 1, "turns": {"<turn number>": [run, ...]}}`; a turn's runs are never overwritten, a new one is added.
Run: `turn`, `versions` {`simulator`, `card_data`, `odds_engine`: short hashes of the files each is made of; a run
whose versions differ from today's is OLD, kept and shown as old}, `trust` ("" = the simulator reproduces the player's
real turn; else "uncertain: simulator differs from your real turn at step N (card X)" or the unnamed counter),
`plays_found`, `states`, `cut` (the enumeration stopped at its cap), from part 4b (2026-12-20) `seconds` (the turn's search time), `plays_searched`, `orders_tested` (board orders tested over those plays), `battles`, `cores` (processes used; runs made before have none of these five), `plays` (at most 25, best first) and
`your_play` (the player's own), each {`steps` (labels), `board` (in the best order found; [card id, attack, health, golden]), `hand`,
`gold`, `yours`, `odds` {`win`, `tie`, `loss`, `battles`, `dealt`, `taken` per battle}}. The odds are the
simulator's own numbers from fresh battles. Written whole through a temporary file; the data folder must exist.

## `data/tavern_rules.json` (private, patch data)
Read by `autobattle/tavern.py` (`load_rules`); replaced whole when a patch changes the numbers (git keeps the old one).
Keys: `schema` (1), `patch` (what it was written for), `source` (where the numbers came from),
`copies` (tier "1".."7" -> copies of each minion in the shared pool), `shop_size` (tier "1".."6" -> minions per shop),
`lobby_type_count` (5), `refresh_cost`, `gold` (`start`, `per_turn`, `max`: the gold curve by turn, used by the by-turn odds), `assumed_tier_by_turn` (list; the default tavern tier for turns 1, 2, ...; the last value repeats; a player assumption, not a game rule). Tiers 1-6 must be present in `copies` and `shop_size`. Values and their
checked state: docs/TAVERN_RULES.md. Never copied into a release (all of `data/` stays out).

## `data/effects/*.py`
Private custom effect files. Shape and rules: `docs/CUSTOM_EFFECTS.md`.

## The game's `Power.log` (read only)
Read by `autobattle/game_log.py`. Checked on the owner's Mac logs, 2026-12-09.
- A solo fight with an empty board: in each combat the log sets `BACON_CURRENT_COMBAT_PLAYER_ID` on both player
  entities (your number, the opponent's number) and builds the opponent's board inside that same action. A side still
  without minions at the next outermost action has none (`LogReader._boards_built`); before that it is "not written
  yet" and the fight is not read. CHECKED on the 37 solo fights of three real games: at that moment both boards were
  always those the fight began with; 4 of them had your board empty, none the opponent's or both.
- Where: Mac `/Applications/Hearthstone/Logs/<session>/Power.log`, one folder
  per game session (the newest is the current one). Windows: the game's
  install folder's `Logs\<session>\Power.log`, by default under
  `C:\Program Files (x86)\Hearthstone\Logs\` (`importer.LOG_FOLDERS`; the
  `Logs` subfolder is confirmed in public tracker source, the default install
  drive is not, see ROADMAP). Tag `POISONOUS` is in HearthSim's tag list.
- Naming the folder yourself (any OS, e.g. a game installed on another drive):
  put the game's `Logs` folder in `log_folder.local.txt` at the project root
  (plain text, one folder per line, blank lines ignored; git-ignored, never
  shipped). If the file has at least one folder, only those are searched; with
  no file or an empty one, the built-in guesses above are used
  (`importer.game_log_folders()`).
- Turning it on: the game writes it only if its `log.config` has a `[Power]`
  part. The file is at Mac `~/Library/Preferences/Blizzard/Hearthstone/log.config`,
  Windows `%LOCALAPPDATA%\Blizzard\Hearthstone\log.config` (create it if
  missing; restart the game after). The owner's Mac file has:
  ```
  [Power]
  LogLevel=1
  FilePrinting=true
  ConsolePrinting=false
  ScreenPrinting=false
  Verbose=true
  ```
  The Windows location is the usual one, not checked on a Windows computer.
- Only `GameState.DebugPrintPower()` lines are read for events and tags;
  `PowerTaskList` lines repeat the same events and are skipped. Card names
  (`entityName=... cardId=...`) are taken from every line: a new shop
  minion is usually named first in a `PowerTaskList` or `DebugPrintOptions`
  line (median 0.03 s after it appears, against 6 s from `GameState` lines
  only; checked 2026-12-10, all 6 logs give the same combats and names as before).
- Every player (R141; checked on the 6 inbox logs, 22 games, 9 solo and 13 Duos, 189 fights): each player has
  ONE own hero object, the first hero object made with that player's number (`PLAYER_ID`); later hero objects with
  the number are fight copies. The game keeps its tags current all game: `HEALTH` - `DAMAGE` = health left,
  `ARMOR` (left out when 0), `PLAYER_TECH_LEVEL`, `PLAYER_LEADERBOARD_PLACE` (in Duos teammates share a place),
  `PLAYER_TRIPLES`, `HERO_POWER` (the hero power's card number; 115 of 115 named by the card file). 1512 of 1512
  player readings at fight start had them. `NEXT_OPPONENT_PLAYER_ID` is on your own hero only, so who fought whom
  elsewhere is not in the log; other players' fights show only as their health going down. Boards: only of fights
  you are in. Other players' shops, buys, gold and tavern spells: not in the log. Opponents' trinkets / quest
  rewards: only on the side that fights you (12 trinkets, 1 quest reward in the 189 fights). No anomaly in the 22
  games. Your gold: `RESOURCES` - `RESOURCES_USED` + `TEMP_RESOURCES` on your player (player block or TAG_CHANGE by
  name); at a refresh button's first block it is the gold before paying (the click's further blocks repeat it);
  known for 408 of 408 counted refreshes. Read by `autobattle/opponents.py`.
- `GameState.DebugPrintGame() - PlayerID=7, PlayerName=<name>`: which name
  belongs to which player. Gem bonuses (`BACON_BLOODGEMBUFFATKVALUE`,
  `BACON_BLOODGEMBUFFHEALTHVALUE`, 0 = none) come in TAG_CHANGE lines naming
  a player. Yours: your name. The opponent's: the player whose `HERO_ENTITY`
  is the opponent hero (the opponent player is renamed for each combat).
  Checked 2026-12-09: 31 of 376 sides had a bonus, growing combat by combat.
  That 0 means the base +1/+1 is a reading of the numbers, not checked
  against a game.
- `GameState.DebugPrintGame() - BuildNumber=258741` (just before GameType)
  is the game version; each combat keeps it (`Combat.build`). Checked in all
  6 of the owner's logs 2026-12-09 (builds 255790 and 258741).
- `GameState.DebugPrintGame() - GameType=GT_BATTLEGROUNDS` marks a game to read;
  `CREATE_GAME` starts a new one.
- `Player ... PlayerID=N GameAccountId=[hi=X ...]`: the player with X != 0 is you.
- Objects: `FULL_ENTITY - Creating ID=N CardID=C` then indented `tag=T value=V`
  lines; later `TAG_CHANGE Entity=[... id=N ...] tag=T value=V`.
- A combat starts when `GameEntity` `BOARD_VISUAL_STATE` becomes 2 (1 = shop).
- The tavern (shop) during the recruit phase: `MINION`s in `ZONE=PLAY`
  controlled by the other player (the innkeeper, `hi=0`), ordered by
  `ZONE_POSITION`. Checked on all 6 logs 2026-12-10: 3/4/5/6 of them by
  tavern tier, never more than 6; a refresh makes new objects; empty right
  after combat until the shop is filled. The opponent's board at combat
  start is made under the same player, so the tavern is read only outside
  combat (`board_now.py`).
  The board is read at the first `BLOCK_START` after that where both players
  have minions in `ZONE=PLAY`, before any start-of-combat effect.
- Read per side at that moment: minions in `PLAY` and in `HAND` (the
  opponent's hand is in the log too), hero health, `PLAYER_CARD_KINDS` cards
  in `PLAY`/`SECRET`, enchantments attached to those minions, and
  enchantments with counters attached to anything else that is not a
  minion (the player's; one on a minion off the board is left out). An
  attached card is made a library player card if its text acts in combat
  or the effect catalog lists it.
- Used tags: `CONTROLLER`, `CARDTYPE`, `ZONE`, `ZONE_POSITION`, `ATK`,
  `HEALTH` minus `DAMAGE`, `TECH_LEVEL` (card tier), `PLAYER_TECH_LEVEL` (on
  the hero), `ARMOR`, `ATTACHED` (what an enchantment hangs on),
  `TAG_SCRIPT_DATA_NUM_1/2/3` (counters), `BACON_EVOLUTION_CARD_ID` (the card a
  player card makes), and keyword tags listed in
  `game_log.LOG_KEYWORDS` (the card file's mechanics use the same names). Cleave has no
  tag, so an imported slot keeps the library minion's own cleave.
- Duos games (`GameType=GT_BATTLEGROUNDS_DUO`, checked on a real game 2026-12-10): your teammate, the next opponent and
  its teammate are tags on the Player entity (`BACON_DUO_TEAMMATE_PLAYER_ID`, `NEXT_OPPONENT_PLAYER_ID`,
  `NEXT_OPPONENT_TEAMMATE_PLAYER_ID`; values = player numbers = hero `PLAYER_ID`), first in its Player block at CREATE_GAME,
  then as `TAG_CHANGE Entity=<your name>`; `BACON_DUO_PLAYER_FIGHTS_FIRST_NEXT_COMBAT` says whether your board (1) or your
  teammate's (0) enters first. At combat start the game writes board copies of the other three players (see
  docs/COMBAT_RULES.md "Duos"). `BACON_CURRENT_COMBAT_PLAYER_ID` on the player entities names the boards fighting now (the first pair's is set at
  the start of the fight's first block, a later board's at the end of its entering spell; the next top-level
  `BLOCK_START` is where start of combat begins: `game_log` reads the real fight entities there). After a reconnect
  a 0 tag is missing from the dump (see docs/COMBAT_RULES.md "Duos"). A player enchantment of another player is a
  `CARDTYPE=ENCHANTMENT` entity with `ATTACHED` = a Player entity and `COPIED_FROM_ENTITY_ID` = a blank placeholder
  in that player's group of the copies. `LogReader.refined` (memory only, not saved anywhere) holds the Duos
  fights again with the real values (`DuosCombat.stage` "fight start" / "board in"); `duos` keeps the start copies.
