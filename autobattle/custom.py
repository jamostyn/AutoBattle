"""Custom effect files: finding and loading them, and the `ctx` object they get.

How to write one: docs/CUSTOM_EFFECTS.md. Files in data/effects/ are private
(never pushed); made-up examples live in autobattle/example_effects/.
"""

import ast
import importlib.util
from dataclasses import dataclass
from pathlib import Path

from . import vocabulary as V
from .models import DataError
from .paths import CARD_DATA_DIR

EXAMPLES_DIR = Path(__file__).resolve().parent / "example_effects"
PRIVATE_DIR = CARD_DATA_DIR / "effects"


@dataclass
class Script:
    name: str          # the file name without .py; minions refer to it by this
    description: str
    run: object        # run(ctx) from the file


def _has_run(source):
    """True unless the file clearly defines no `run` at its top level (so a helper script is never executed).
    A file that does not parse is left to the normal load, which reports the mistake."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return True
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "run":
            return True
        if isinstance(node, (ast.Import, ast.ImportFrom)) and any((a.asname or a.name) == "run" for a in node.names):
            return True
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else []
        if any(isinstance(t, ast.Name) and t.id == "run" for t in targets):
            return True
    return False


def _load_file(path):
    try:
        source = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        raise DataError(f"Effect file {path} could not be read: {err!r}") from err
    if not _has_run(source):
        raise DataError(f"Effect file {path} needs a function: def run(ctx):")
    spec = importlib.util.spec_from_file_location(f"autobattle_effect_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as err:  # any mistake in the file: report it, don't crash
        raise DataError(f"Effect file {path} could not be loaded: {err!r}") from err
    run = getattr(module, "run", None)
    if not callable(run):
        raise DataError(f"Effect file {path} needs a function: def run(ctx):")
    return Script(path.stem, str(getattr(module, "DESCRIPTION", "")) or path.stem, run)


def load_scripts(folders=(EXAMPLES_DIR, PRIVATE_DIR)):
    """Every effect file in the folders, by name. Files starting with _ are skipped.
    Two files with the same name is an error, so a minion never runs the wrong one."""
    scripts = {}
    for folder in map(Path, folders):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.py")):
            if path.name.startswith("_"):
                continue
            if path.stem in scripts:
                raise DataError(f"Two effect files are called {path.stem!r}; rename one ({path}).")
            scripts[path.stem] = _load_file(path)
    return scripts


class EffectContext:
    """The `ctx` a custom effect's run(ctx) receives."""

    def __init__(self, battle, moment):
        self._battle = battle
        self._moment = moment
        self.me = moment.owner                  # the minion (or player card) whose effect this is
        # Counters of the card this effect comes from (an attached card has its own); [] if none.
        self.values = list(moment.owner.values if moment.values is None else moment.values)
        self.is_player_card = not hasattr(moment.owner, "template")
        self.event_minion = moment.event_minion  # what set it off (may be None)
        self.rng = battle.rng                   # use this for any randomness
        self.placed = 0                         # minions summoned so far by this run

    @property
    def friends(self):
        """Living minions on this minion's side, left to right (includes me)."""
        return [f for f in self._moment.side.fighters if f.alive]

    @property
    def enemies(self):
        return [f for f in self._moment.enemy.fighters if f.alive]

    def summon(self, name, count=1):
        """Summon `count` copies of library minion `name` to the right of me.
        Returns how many fit on the board."""
        battle, moment = self._battle, self._moment
        newcomers = [battle.new_fighter(battle.template(name)) for _ in range(count)]
        for newcomer in newcomers:
            newcomer.fresh = True  # made from its card: this game's bonuses apply, as for built-in summons
        placed = battle.summon_into(moment.side, moment.enemy, moment.position + self.placed, newcomers)
        self.placed += placed
        return placed

    def buff(self, fighter, attack=0, health=0):
        fighter.attack += attack
        fighter.health += health

    def give_keyword(self, fighter, keyword):
        if keyword not in V.KEYWORDS:
            raise DataError(f"Unknown keyword {keyword!r}; use one of: {', '.join(V.KEYWORDS)}.")
        fighter.keywords.add(keyword)

    def damage(self, fighter, amount):
        """Effect damage: respects divine shield, never poisonous."""
        self._battle.deal(None, fighter, amount)

    def log(self, text):
        self._battle.note(f"   {text}")
