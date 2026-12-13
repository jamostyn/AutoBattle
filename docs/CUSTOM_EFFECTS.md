# Custom effect files

For card effects the built-in actions cannot express. Each effect is one
small Python file; a minion uses it by choosing "Custom effect (an effect
file)" in its effect form, with any trigger.

## Where they live
- `data/effects/` - your real ones. Private: the whole `data/` folder is
  never in a public release (private workspace repo only).
- `autobattle/example_effects/` - made-up examples, public.
- The installed app reads `effects/` in its card-data folder. File > Import card data never copies scripts
  there (they are programs); put your own in by hand.
- The file name (without `.py`) is the effect's name. Names must be unique
  across both folders. Files starting with `_` are ignored (drafts, helpers).
- Top level of `data/effects/*.py` is for effect files ONLY: the app runs every
  file there. Helper or research scripts go in `data/effects/tools/` (not read
  by the app). A file there without `def run(ctx)` shows the "needs a function"
  pop-up at start; the loader does not run such a file, and a private test
  (`data/tests/test_effects_folder.py`) fails on it.
- After adding or changing a file while the window is open, press
  "Reload effect files" on the Minions tab.

## Shape of a file
```python
DESCRIPTION = "Gain attack equal to the attacker's attack."  # shown in the form

def run(ctx):
    if ctx.event_minion is not None:
        ctx.buff(ctx.me, attack=ctx.event_minion.attack)
```

## What `ctx` offers
| Name | What it is |
|---|---|
| `ctx.me` | The minion whose effect this is (for deathrattles it is already off the board), or the player card |
| `ctx.is_player_card` | True when `ctx.me` is a player card (it has a name, no stats and no board position) |
| `ctx.values` | Counters of the card the effect comes from, e.g. `[3, 1]` (up to 3); `[]` if none. For an attached card these are its own, not its minion's |
| `ctx.event_minion` | The minion that set it off, or None (table in COMBAT_RULES.md) |
| `ctx.friends` / `ctx.enemies` | Living minions on each side, left to right (`friends` includes me) |
| `ctx.rng` | The battle's random generator. Use it, never `random`, so seeded runs repeat |
| `ctx.summon(name, count=1)` | Summon library minions to the right of me; returns how many fit |
| `ctx.buff(minion, attack=0, health=0)` | Add stats |
| `ctx.give_keyword(minion, keyword)` | Keyword word as in `vocabulary.KEYWORDS`, e.g. `"divine_shield"` |
| `ctx.damage(minion, amount)` | Effect damage (divine shield applies, never poisonous) |
| `ctx.log(text)` | A line in the "Watch one battle" play-by-play |

Each minion has `.name`, `.attack`, `.health`, `.keywords` (a set),
`.alive`, and `.template` (the library minion: `.tier`, `.types`, `.effects`).

## Safety
- The app runs these files as code. Only use files you or Claude wrote.
- A mistake in a file shows as a pop-up naming the file; it does not crash
  the window.

## Tests for private effects
Put them in `data/tests/` (private). Run them with:
`python3 -m unittest discover -s data/tests` (from the project folder; checked 2026-12-09)
