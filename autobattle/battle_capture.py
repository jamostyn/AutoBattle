"""One battle recorded step by step: both boards at every line of the battle's
play-by-play, with who attacked whom. No window, no files, nothing drawn: the
battle replay window (gui/battle_view.py) and the demo video tool
(tools/demo_video.py) both draw from this.

`RecordingBattle` is a normal Battle that uses only the hooks combat.py
documents for overriding (`note`, `_pick_target`) plus `deal` (to know who lost
a divine shield). A step shows the board at that log line, so a mid-attack
state (a minion at 0 or below health just before its death line) can appear.
"""

import random
import re
from dataclasses import dataclass, field

from . import vocabulary as V
from .combat import Battle

ATTACKER, TARGET, SOURCE, NEW, SHIELD = "attacker", "target", "source", "new", "shield"
# Short marker per keyword (only keywords the game shows on a card).
MARKERS = {V.TAUNT: "TAUNT", V.DIVINE_SHIELD: "SHIELD", V.POISONOUS: "POISON", V.VENOMOUS: "VENOM",
           V.WINDFURY: "WINDFURY", V.REBORN: "REBORN", V.CLEAVE: "CLEAVE", V.STEALTH: "STEALTH",
           V.RESILIENT: "RESILIENT", V.RESILIENT_TWICE: "RESILIENT x2"}


@dataclass
class Card:
    """One minion on a board at one moment."""
    ident: int
    name: str
    attack: int
    health: int
    keywords: tuple
    dying: bool = False  # drawn as a ghost: it has just died


@dataclass
class Step:
    """One line of the play-by-play, with the boards to show for it."""
    text: str
    kind: str                                   # attack / effect / dies / summoned / shield / other
    boards: tuple = ()                          # (side A cards, side B cards)
    roles: dict = field(default_factory=dict)   # card ident -> "attacker" / "target" / "source" / "new" / "shield"


def snapshot(battle):
    return tuple([Card(id(f), f.name, f.attack, f.health, tuple(sorted(f.keywords)))
                  for f in side.fighters] for side in battle.sides)


class RecordingBattle(Battle):
    """A Battle that keeps a picture of both boards at every play-by-play line."""

    def __init__(self, *args, **kwargs):
        # Set before Battle.__init__: it can already write lines (e.g. a minion
        # summoned while the boards are set up), and note() needs these.
        self.steps = []
        self._pick = None
        self._victim = None
        super().__init__(*args, **{**kwargs, "keep_log": True})

    def deal(self, source, victim, amount):
        self._victim = victim   # the shield lines are written inside deal: they name the victim
        super().deal(source, victim, amount)

    def _pick_target(self, attacker, candidates):
        target = super()._pick_target(attacker, candidates)
        self._pick = (attacker, target)
        return target

    def note(self, text):
        super().note(text)
        line = text.strip()
        boards = snapshot(self)
        step = Step(plain_words(line), "other", boards)
        if " attacks " in line and self._pick:
            attacker, target = self._pick
            step.kind = "attack"
            step.text = (f"Warband {line[0]}: {attacker.name} ({attacker.attack}/{attacker.health}) "
                         f"attacks {target.name} ({target.attack}/{target.health})")
            step.roles = {id(attacker): ATTACKER, id(target): TARGET}
        elif line.endswith(" dies") and line[1:3] == ": ":
            step.kind = "dies"
            dead = self.sides["AB".index(line[0])].dead[-1]
            side_cards = list(boards["AB".index(line[0])])
            spot = dead.left_at[1] if dead.left_at else len(side_cards)
            side_cards.insert(spot, Card(id(dead), dead.name, dead.attack, max(dead.health, 0),
                                         tuple(sorted(dead.keywords)), dying=True))
            step.boards = tuple(side_cards if i == "AB".index(line[0]) else b for i, b in enumerate(boards))
            step.roles = {id(dead): TARGET}
        elif line.endswith(" is summoned"):
            step.kind = "summoned"
        elif line.endswith(("loses its divine shield",)) or "'s divine shield holds" in line:
            step.kind = "shield"
            if self._victim is not None:
                step.roles = {id(self._victim): SHIELD}
        elif re.match(r"[AB]: .+ - ", line):
            step.kind = "effect"
            label, owner = line[0], line[3:].split(" - ")[0]
            side = self.sides["AB".index(label)]
            step.roles = {id(f): SOURCE for f in side.fighters if f.name == owner}
        self.steps.append(step)


def plain_words(line):
    """One play-by-play line in everyday words."""
    if match := re.match(r"([AB]): (.+) - (.+)", line):
        return f"Warband {match[1]}: {match[2]}'s effect. {match[3]}"
    if match := re.match(r"([AB]): (.+) (\d+/\d+) is summoned", line):
        return f"Warband {match[1]} gets a new minion: {match[2]} ({match[3]})"
    if match := re.match(r"([AB]): (.+) dies", line):
        return f"Warband {match[1]}: {match[2]} dies"
    if match := re.match(r"(.+)'s divine shield holds \((\d+) more\)", line):
        return f"{match[1]}'s divine shield holds"
    return line


def record(minions, warband_a, warband_b, seed, **options):
    """Run one battle (options: Battle's scripts, player_cards). Returns
    (start boards, steps with boards to show, end boards, the battle's Result)."""
    battle = RecordingBattle(minions, warband_a, warband_b, rng=random.Random(seed), **options)
    start = snapshot(battle)
    result = battle.run()
    end = snapshot(battle)
    steps = battle.steps
    for i, step in enumerate(steps):  # an effect line is written before it runs: show what it did
        if step.kind == "effect":
            later = steps[i + 1].boards if i + 1 < len(steps) else end
            step.boards = tuple([c for c in side if not c.dying] for side in later)
    before = start
    for step in steps:  # a minion not on the board in the step before is new
        old = {c.ident for side in before for c in side}
        for side in step.boards:
            step.roles.update({c.ident: NEW for c in side if c.ident not in old and not c.dying
                               and c.ident not in step.roles})
        if step.kind != "effect":   # an effect step shows what the effect did: look ahead, not a base
            before = tuple([c for c in side if not c.dying] for side in step.boards)
    return start, steps, end, result


def spot(step, role):
    """(side index, position) of the first card with this role in the step's boards, or None."""
    for side, cards in enumerate(step.boards):
        for position, card in enumerate(cards):
            if step.roles.get(card.ident) == role:
                return side, position
    return None


def arrow(step):
    """((side, position) of the attacker, (side, position) of the target) for an attack
    step, else None. A target that died in this step shows as its ghost."""
    if step.kind != "attack":
        return None
    attacker, target = spot(step, ATTACKER), spot(step, TARGET)
    return (attacker, target) if attacker and target else None
