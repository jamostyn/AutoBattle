"""Check real games the owner put in the project's git-ignored `inbox/` folder.

WHAT THIS CAN AND CANNOT SAY (binding, KNOWLEDGE.md): it only confirms whether
what really happened is POSSIBLE in the simulator. One real game says nothing
about odds, so nothing here reports a chance of the real result and a real game
is never evidence that the simulator's odds are right or wrong.

Each file is a test copy made by export_game (or any Power.log). For every
combat in it the program rebuilds both warbands the normal way (the same
import steps as the private replay check), fights them `runs` times, and asks:
did the real result (you won / lost / tied, and the damage) appear in at least
one simulated run? Yes = "possible". No = "NOT SEEN in N runs" (flagged: a rule
or card effect may be missing, or the outcome is very rare).

The private board-by-board replay over the same files is
`python3 -I data/effects/tools/replay_inbox.py .` (private, so not part of this
tool). It also says which real action (an attack, a target, a board) the
simulator could not reproduce. Inbox files are real data: never committed,
never used in tests or releases (KNOWLEDGE.md).
Run (from the project folder):  python3 -m tools.inbox_check [--runs N] [--inbox FOLDER]
A dev tool (tools/): the app never imports it.
"""

import sys
from dataclasses import dataclass
from pathlib import Path

from autobattle.card_effects import load_catalog, usable_catalog
from autobattle.card_file import load_cards
from autobattle.duos import simulate_duos
from autobattle.live import odds
from autobattle.models import DataError
from autobattle.replay_file import read_replay
from autobattle.replay_fight import WINNER, ScratchLibrary, setup_duos
from tools.workspace_logs import INBOX_DIR, files_in

DEFAULT_RUNS = 500


@dataclass
class CombatCheck:
    label: str
    actual: str = ""          # "won", "lost", "tie", or "" if the log never showed it
    runs: int = 0             # simulated battles (0: not simulated)
    possible: bool | None = None  # the real result appeared in a run; None: not simulated or result unknown
    actual_damage: int = 0
    note: str = ""            # why it was not simulated
    team: bool = False        # a Duos fight: the check is on the whole team fight (all four boards)

    def flagged(self):
        return self.possible is False

    def line(self):
        if not self.runs:
            return f"{self.label}: not simulated ({self.note})"
        real = self.actual or "unknown"
        if self.actual in ("won", "lost"):
            real += f", {self.actual_damage} damage"
        if self.team:
            real += "; team fight"
        if self.possible is None:
            return f"{self.label}: real result unknown (the log never showed it)"
        if self.possible:
            return f"{self.label}: possible (real: {real})"
        return f"{self.label}: NOT SEEN in {self.runs} runs (real: {real})  <-- FLAG"


def inbox_files(inbox=INBOX_DIR):
    """The files to check, in name order (hidden files skipped); only inside the workspace."""
    return files_in(inbox)


def check_file(path, cards, catalog, runs=DEFAULT_RUNS, seed=1):
    """One CombatCheck per combat in the file. Raises DataError if it can't be read."""
    replay = read_replay(path)
    names = {**replay.names, **{c: i.name for c, i in cards.items()}}
    checks = []
    library = ScratchLibrary()   # in memory only: nothing is saved
    for fight in replay.fights:
        combat = fight.combat
        label = f"{Path(path).name} g{combat.game} c{combat.number}"
        result, damage = fight.result, fight.damage
        check = CombatCheck(label, result, actual_damage=damage)
        checks.append(check)
        try:
            if fight.duos is not None:   # all four boards: the real result is the team's
                check.team = True
                stats = simulate_duos(setup_duos(fight.duos, cards, catalog, names), runs, seed=seed)
            else:
                stats = odds(combat, library, cards, catalog, runs, seed=seed, names=names)
        except DataError as problem:
            check.note = str(problem)
            continue
        check.runs = stats.runs
        if result in WINNER:
            check.possible = stats.seen(WINNER[result], damage)
    return checks


def summary(checks):
    """Short totals over a list of CombatCheck."""
    done = [c for c in checks if c.runs]
    flagged = [c for c in done if c.flagged()]
    return [f"{len(checks)} combat(s): {len(done)} simulated, {len(checks) - len(done)} not simulated.",
            f"Possible in the simulator: {sum(1 for c in done if c.possible)}. "
            f"NOT SEEN: {len(flagged)}." + "".join(f"\n  {c.label}" for c in flagged),
            "This only shows what is possible in the simulator, not how likely it is.",
            *(["Which real action the simulator could not reproduce: python3 -I data/effects/tools/replay_inbox.py ."]
              if flagged else [])]


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)

    def option(name, default):
        return args[args.index(name) + 1] if name in args else default
    try:
        runs, inbox = int(option("--runs", DEFAULT_RUNS)), Path(option("--inbox", INBOX_DIR))
        files = inbox_files(inbox)
        if not files:
            print(f"No files in {inbox}. Copy exported games into it first.")
            return 0
        cards = load_cards()
        catalog, unusable = usable_catalog(cards, load_catalog())
        print("\n".join(unusable.values()), end="\n" if unusable else "")
        everything = []
        for path in files:
            checks = check_file(path, cards, catalog, runs)
            everything += checks
            print(f"== {path.name}")
            print("\n".join(c.line() for c in checks) or "(no combats found)")
        print("\n== Totals\n" + "\n".join(summary(everything)))
        return 0
    except (DataError, ValueError) as problem:
        print(problem, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
