"""Odds for each combat as it happens, with no window and no thread.

The overlay feeds `OddsBoard` the combats `live.LogFollower` reads (a reader that
also tells results: game_story.StoryReader). For the newest combat the board
makes an entry, hands it to a `submit` function (the overlay's background worker
runs `simulate_entry`), and keeps the last few entries. When the log later shows
the combat's result, the entry gets it next to the simulator's own numbers.

BINDING: the odds are the simulator's own numbers. A real result
only says whether it was POSSIBLE in the simulator ("possible" / "NOT SEEN in N
runs"); one real game is never a judgement of the odds, so no line here says
the odds were right or wrong.
"""

import re
from dataclasses import dataclass, field

from . import odds_text
from .card_file import acts_in_combat
from .duos import DuosStats, simulate_duos
from .duos_odds import short_line
from .models import DataError
from .replay_fight import WINNER, setup_duos, setup_fight, simulate
from .simulate import Stats, error_mark

STAGES = (200, 800, 2000)   # battles added per step: 200, then 1000, then 3000 in all
KEEP = 3                    # combats kept on screen
ROUGH_NAMED = 2             # rough cards named in a line; the rest are counted


@dataclass
class OddsEntry:
    """One combat's odds, filled in while they are worked out."""
    game: int
    number: int
    hero: str = ""                                 # the opponent's hero name
    rough: list = field(default_factory=list)      # "Name (approx)" for cards the simulator does not fully handle
    stats: Stats | None = None                     # a snapshot after each step; never changed once set
    target: int = sum(STAGES)                      # battles planned
    state: str = "waiting"                         # waiting, running, done, stopped, failed
    note: str = ""                                 # why nothing was simulated
    result: str = ""                               # the real result: "won", "lost", "tie", or "" if not seen yet
    damage: int = 0                                # the real damage
    unread: bool = False                           # a Duos game whose teams were not read: no odds are shown
    duos: bool = False                             # a Duos fight: simulate_entry is given the game_log.DuosCombat,
                                                   # stats are DuosStats, and no "real:" part is shown (see format_line)
    refined: str = ""                              # when the stats come from the real fight entities rather than the
                                                   # start copies: "fight start" / "board in" (DuosCombat.stage), shown
    notes: list = field(default_factory=list)      # cards whose base stats came from the log (FightSetup.notes)
    time: str = ""                                 # when the fight began, as the log says (Combat.time)


def side_cards(side):
    """Every card id on one logged side that could act in the fight, once each."""
    ids = [m.card_id for m in side.minions]
    ids += [a["card"] for m in side.minions for a in m.attached]
    ids += [p["card"] for p in side.player_cards] + [side.hero_card]
    return list(dict.fromkeys(i for i in ids if i))


MISSING = "missing"   # rules text that acts in combat, and nothing in the simulator for it


def rough_kinds(card_ids, cards, catalog, status):
    """{card id: "approx" / "partial" / MISSING} for those of these cards the simulator does not fully handle."""
    covered = set(catalog) | {key.split("/")[0] for key in catalog}
    kinds = {i: status.get(i) or (MISSING if i in cards and i not in covered and acts_in_combat(cards[i]) else "")
             for i in card_ids}
    return {i: kind for i, kind in kinds.items() if kind}


def rough_cards(combat, cards, catalog, status, names=None):
    """"Name (approx)" / "(partial)" / "(missing)" for each card in the combat the
    simulator does not fully handle: marked in the status file, or rules text that
    acts in combat with no catalog entry. A hint, not a proof: text that only
    matters outside the fight can be flagged too."""
    names = names or {}
    ids = side_cards(combat.you) + side_cards(combat.opponent)
    return [f"{(cards[i].name if i in cards else None) or names.get(i) or i} ({kind})"
            for i, kind in rough_kinds(ids, cards, catalog, status).items()]


def _add(total, part):
    if isinstance(part, DuosStats):
        total.merge(part)
        return
    total.runs += part.runs
    total.wins_a += part.wins_a
    total.wins_b += part.wins_b
    total.ties += part.ties
    total.capped += part.capped
    if part.errors:
        total.add_error(part.first_error, part.errors)
    total.damage_a += part.damage_a
    total.damage_b += part.damage_b
    total.outcomes.update(part.outcomes)


def simulate_entry(entry, combat, cards, catalog, names=None, stages=STAGES, seed=None, stop=None):
    """Work out one entry's odds, in steps, putting a fresh snapshot into entry.stats
    after each step so a window can show the first numbers early. Runs on whatever
    thread calls it: entry.stats is only ever replaced by a finished snapshot (never
    changed in place), so a window reading it from its own thread sees whole numbers. stop: a function; True ends the work (a newer combat began)
    and leaves what was done so far. Never raises: a problem goes in entry.note."""
    entry.state = "running"
    stage = getattr(combat, "stage", "")   # a second look (game_log.DuosCombat.stage): the first estimate stays
    try:                                    # on screen until this run has its second step
        # the replay viewer's way of building boards
        setup, fight = (setup_duos(combat, cards, catalog, names), simulate_duos) if entry.duos \
            else (setup_fight(combat, cards, catalog, names), simulate)
        entry.notes = list(setup.notes)   # replaced whole: the window thread reads it
        total = DuosStats() if entry.duos else Stats()
        for step, runs in enumerate(stages):
            _add(total, fight(setup, runs, seed=None if seed is None else seed + step, stop=stop))
            if not stage or step >= min(1, len(stages) - 1):
                snapshot = type(total)()
                _add(snapshot, total)
                entry.stats, entry.refined = snapshot, stage
            if stop is not None and stop():
                entry.state = "stopped"
                return
        entry.state = "done"
    except DataError as problem:
        entry.state, entry.note = "failed", f"not simulated ({problem})"
    except Exception as problem:  # a thread must not die with the window still open
        entry.state, entry.note = "failed", f"simulator error ({type(problem).__name__}: {problem})"


def possible(entry):
    """True / False: the real result appeared / did not appear in the runs so far. None: no result or no runs."""
    stats = entry.stats
    if stats is None or not stats.runs or entry.result not in WINNER:
        return None
    return stats.seen(WINNER[entry.result], entry.damage)


def format_line(entry):
    """The overlay's line for one combat, e.g.
    'vs Hero: win 60.00% · tie 10.00% · loss 30.00% · avg dmg +5.00 / -7.00 · 1000 runs'."""
    head = f"vs {entry.hero or 'opponent'}: "
    stats = entry.stats
    if stats is None or not stats.runs:
        return head + (entry.note or "working out the odds...")
    if entry.duos:  # the team fight; the real result of one board says nothing about the team fight
        return head + short_line(stats) + (f" ({entry.refined})" if entry.refined else "")
    gain = f"+{odds_text.damage(stats.damage_a, stats.wins_a)}"
    loss = f"-{odds_text.damage(stats.damage_b, stats.wins_b)}"
    line = (f"{head}win {stats.percent_text(stats.wins_a)} · tie {stats.percent_text(stats.ties)} · "
            f"loss {stats.percent_text(stats.wins_b)} · avg dmg {gain} / {loss}{error_mark(stats)} · {stats.runs} runs")
    if entry.rough:
        more = len(entry.rough) - ROUGH_NAMED
        line += " · rough: " + ", ".join(entry.rough[:ROUGH_NAMED]) + (f" +{more}" if more > 0 else "")
    if entry.result:
        real = entry.result + (f", {entry.damage} damage" if entry.result != "tie" else "")
        verdict = possible(entry)
        line += f" — real: {real}: " + ("possible" if verdict else f"NOT SEEN in {stats.runs} runs")
    return line


WAITING = "waiting for fight…"
WORKING = "working out the odds…"


def compact_text(entries):
    """The overlay's whole default view: the newest fight's overall odds, e.g.
    'Win 60.00% · Tie 10.00% · Loss 30.00%' (a Duos fight: the team's). Nothing else. These are the
    simulator's own numbers (binding rule above), so no real result is added."""
    if not entries:
        return WAITING
    entry = entries[-1]
    stats = entry.stats
    if stats is None or not stats.runs:
        return entry.note or WORKING
    return (f"Win {stats.percent_text(stats.wins_a)} · Tie {stats.percent_text(stats.ties)} · "
            f"Loss {stats.percent_text(stats.wins_b)}" + error_mark(stats)
            + (f" ({entry.refined})" if entry.refined else ""))


def widest_compacts(entries, digit="8"):
    """The longest lines ``compact_text`` can give for the newest fight while its numbers are worked out; the
    overlay keeps room for the widest of them, so it doesn't change width at each update. ``digit``: the widest
    digit of the font in use (in some fonts a 1 is narrower than an 8, and "<" wider than either). Two lines of
    numbers are enough, as the three shares add up to 100%: three ordinary ones, or nearly all in one and the
    least that so many battles can show in the other two."""
    newest = entries[-1] if entries else None
    runs = sum(STAGES)
    least = odds_text.percent(1, runs)
    shares = [("88.88%",) * 3, (odds_text.percent(runs - 1, runs), least, least)]
    lines = [f"Win {a} · Tie {b} · Loss {c}" for a, b, c in shares]
    if newest and newest.stats and newest.stats.errors:   # a fault in the program, so room only once there is one
        lines = [line + error_mark(Stats(errors=runs)) for line in lines]
    if newest and newest.duos:
        lines = [f"{line} ({stage})" for line in lines for stage in ("fight start", "board in")]
    return [WAITING, WORKING, *(re.sub(r"\d", digit, line) for line in lines)]


class OddsBoard:
    """The last few combats' odds. `submit(entry, combat, names)` starts the work
    (any thread; it must end up calling simulate_entry)."""

    def __init__(self, cards, catalog, submit, status=None, keep=KEEP):
        self.cards, self.catalog, self.status = cards or {}, catalog or {}, status or {}
        self.submit, self.keep = submit, keep
        self.entries = []   # oldest first
        self._held = None   # the newest combat read while the log was still being caught up
        self._looked = 0    # how many of the reader's refined fights were handled
        self.history = {}   # (game, combat number) -> {stage: the estimate shown}, for the game record (game_record.py)
        self._noted = set()  # card-data lines already handed out by new_notes (kept across logs: said once)

    def reset(self):
        """A different log is followed: forget everything."""
        self.entries, self._held, self._looked, self.history = [], None, 0, {}

    def update(self, combats, reader, behind=0):
        """combats: what LogFollower.poll just returned. reader: its StoryReader (for results).
        behind: bytes of the log not read yet. Only the newest combat gets odds, and only once the
        log is caught up, so reading an old log never fights its old combats."""
        if combats:
            self._held = combats[-1]
        if self._held is not None and not behind:
            self._start(self._held, reader.card_names, reader)
            self._held = None
        if not behind:
            self._look_again(reader)
        self._add_results(reader)
        self._note_shown()

    def _note_shown(self):
        """Keep each combat's estimates after it leaves the screen: the first one ("first") and the Duos
        second looks ("fight start" / "board in"), as the simulator's own numbers (never a verdict)."""
        for e in self.entries:
            stats = e.stats
            slot = self.history.get((e.game, e.number), {}).get(e.refined or "first")
            if stats is None or not stats.runs or (slot and slot["runs"] >= stats.runs):
                continue
            self.history.setdefault((e.game, e.number), {})[e.refined or "first"] = {
                "runs": stats.runs, "win": round(stats.percent(stats.wins_a), odds_text.DECIMALS),
                "tie": round(stats.percent(stats.ties), odds_text.DECIMALS),
                "loss": round(stats.percent(stats.wins_b), odds_text.DECIMALS),
                "duos": e.duos}

    def _look_again(self, reader):
        """A Duos fight whose real fight entities were read (reader.refined, game_log): run the newest
        entry again with them. The first estimate stays shown until the new run has numbers (simulate_entry)."""
        refined = getattr(reader, "refined", ())
        new, self._looked = refined[self._looked:], len(refined)
        entry = self.entries[-1] if self.entries else None
        latest = [d for d in new if entry and (d.game, d.number) == (entry.game, entry.number)]
        if latest and entry.duos:
            self.submit(entry, latest[-1], reader.card_names)

    def _start(self, combat, names, reader):
        duos = next((d for d in getattr(reader, "duos", ()) if (d.game, d.number) == (combat.game, combat.number)),
                    None)
        side = combat.opponent
        hero = names.get(side.hero_card) or getattr(self.cards.get(side.hero_card), "name", "")
        entry = OddsEntry(combat.game, combat.number, hero,
                          rough_cards(combat, self.cards, self.catalog, self.status, names), time=combat.time)
        entry.duos = duos is not None
        entry.unread = getattr(combat, "teams_unread", False) and duos is None
        self.entries = (self.entries + [entry])[-self.keep:]
        if entry.unread:   # a solo fight in a Duos game would be the wrong odds: simulate nothing
            entry.state, entry.note = "failed", "Duos teams not read from the log"
            return
        self.submit(entry, duos or combat, names)

    def _add_results(self, reader):
        waiting = {(e.game, e.number): e for e in self.entries if not e.result}
        for story in getattr(reader, "stories", ()):
            for turn in story.turns:
                entry = waiting.get((story.number, turn.combat_number))
                if entry is not None and turn.result:
                    entry.result, entry.damage = turn.result, turn.damage

    def new_notes(self):
        """Card-data lines (log_stats) from the entries that were not handed out before, once each."""
        fresh = [n for e in self.entries for n in e.notes if n not in self._noted]
        fresh = list(dict.fromkeys(fresh))
        self._noted.update(fresh)
        return fresh

    def last_fight(self):
        """(game, fight number, time it began) of the newest fight shown, or None before the first: the fight
        "Best order" looks at from the overlay (read_replay numbers fights the same way; the time tells a log
        that started over)."""
        newest = self.entries[-1] if self.entries else None
        return (newest.game, newest.number, newest.time) if newest else None

    def lines(self):
        """Lines to show, newest first."""
        return [format_line(e) for e in reversed(self.entries)]
