# Change protocol: every place each kind of change touches

## New keyword
1. `autobattle/vocabulary.py`: constant + entry in `KEYWORDS` (the minion form picks it up from there).
2. `autobattle/combat.py` or `actions.py`: the behaviour, written as `V.<NAME>`.
   `test_every_keyword_is_used_by_the_engine` fails until this is done.
3. `tests/test_combat.py`: a test naming the mistake it catches.
4. `docs/COMBAT_RULES.md`: the rule, if it needs more than the one-line wording.
5. If the game has it: `game_log.LOG_KEYWORDS` (its log tag name, also used
   for the card file's mechanics) and a line in `tests/test_import.py`.

## New effect action (e.g. "give a keyword")
1. `vocabulary.py`: constant + `ACTIONS`; its row in `ACTION_FIELDS`
   (required and optional fields; `"type"` there makes it type-filterable);
   `TARGETS` if it needs a target; `COUNTER_FIELDS` if counters can add to it.
   `FieldTableTests` (tests/test_library.py) checks these lists agree.
2. `models.py`: a value check in `_VALUE_CHECKS` if its fields need more
   than being present (numbers in range, a known choice); `describe_effect`.
3. `actions.py`: a function + entry in `ACTION_RUNNERS`
   (`test_every_action_has_a_runner` guards this). Any randomness through
   `battle.choose` / `choose_many` / `distribute`, and add the action to
   `SteerableRandomTests`.
4. `gui/effect_editor.py`: fields in `_rows_for_action` and `get_effect`
   (`test_form_makes_a_valid_effect_for_every_action` checks the form
   against the table).
5. Tests in `test_effects.py` and `test_gui.py`; `docs/DATA_FORMATS.md` field list;
   `docs/COMBAT_RULES.md` "What effects do".
   If a field names a minion type or minion, add it to `card_effects.GROUP_FIELDS`. Published
   card data that uses the action (or any new special value) needs a higher `needs_app`.
6. Every finished change: a `docs/WORKLOG.md` entry, its `docs/ROADMAP.md`
   status, and the test count in `CLAUDE.md`.

## New on/off switch on an effect (e.g. `attacks_now`)
1. `vocabulary.py`: the constant (with a comment), `SWITCHES`, and the
   optional fields of each action that uses it in `ACTION_FIELDS`. Any
   other action then refuses it by itself. Allowed only where `ACTION_FIELDS` lists it; no allow-check in `models`.
2. Its rule in the action's runner (`actions.py`); `models.describe_effect`.
3. `gui/effect_editor.py`: a `BooleanVar`, a row in `_rows_for_action`, and
   `get_effect`.
4. Tests (engine, the form); `docs/DATA_FORMATS.md`. A test that reads the private card catalog (real card ids)
   goes in `data/tests/`, not `tests/`; `tests/__init__.py` loads it.
5. A switch tied to one trigger (`each_excess`, `first`) is checked in `models.validate_effect`. Added to an existing
   catalog entry, it goes in `newer_effects`; check the card data with the released apps' code.

## New trigger (e.g. "when this attacks")
1. `vocabulary.py`: constant + `TRIGGERS`.
2. `combat.py`: fire it at the right moment
   (`test_every_trigger_is_used_by_the_engine` guards this).
3. Test in `test_effects.py`; the timing table in `docs/COMBAT_RULES.md`.
4. If one friendly minion sets it off, add it to `EVENT_TYPE_TRIGGERS`; if it
   fires once per combat by nature, to `ONCE_PER_COMBAT_TRIGGERS`.
5. If it does not need the owner on the board, add it to `PLAYER_TRIGGERS`
   and fire it for `side.players` too (`_fire_player`).

## New target
1. `vocabulary.py`: constant + `FRIEND_TARGETS` or `DAMAGE_TARGETS`.
2. `actions.py`: a rule in `pick_targets` (`test_every_target_has_a_rule` guards this).
3. Expected names in `TargetTests.test_each_fixed_target_rule`.

## New custom effect (one card's unique effect)
1. `data/effects/<name>.py` with `DESCRIPTION` and `run(ctx)` (docs/CUSTOM_EFFECTS.md).
2. A test in `data/tests/` that names the mistake it catches.
3. Press "Reload effect files", then pick it in the minion's effect form.
Nothing in the public code changes.

## New field on a minion or warband
`models.py` (dataclass, validation, description), the form or tab that edits it,
`docs/DATA_FORMATS.md`, and a save/load test. Give the field a default so
older library files still load.
