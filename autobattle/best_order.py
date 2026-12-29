"""One "Best order" question from start to end: find the fight in its file, build its boards, search. Made to run
off the window's thread: `run` fills in plain fields the window reads on its own timer. No window, no thread here."""

import time
from dataclasses import dataclass, field

from .card_effects import load_catalog, load_status, status_with_missing, usable_catalog
from .card_file import load_cards
from .game_log import Combat
from .live_odds import rough_cards
from .models import DataError
from .order_crew import best_orders
from .order_fights import your_board
from .order_search import View
from .order_text import gain_text, moved
from .replay_fight import setup_duos, setup_fight
from .replay_file import read_replay


@dataclass
class Card:
    """One of your minions, as the window shows it."""
    name: str
    card_id: str        # for its picture ("" if unknown)
    attack: int
    health: int
    extras: tuple = ()  # its keywords and the things attached to it, as words (to tell copies apart)


@dataclass
class Fight:
    """The chosen fight, ready to search."""
    setup: object                              # FightSetup or DuosSetup
    mine: int = 0                              # Duos: which of the team's boards is yours
    duos: bool = False
    label: str = ""
    rough: list = field(default_factory=list)  # cards the simulator handles only roughly or not at all


def load_data():
    """(cards, catalog, status) of the private card data; empty without it."""
    try:
        cards = load_cards()
    except (DataError, OSError):
        cards = {}
    catalog, unusable = usable_catalog(cards, load_catalog())
    return cards, catalog, status_with_missing(load_status(), unusable)


def find_fight(path, key, read=read_replay, load=load_data):
    """The fight `key` (game, fight number) of a replay file; a third part, the time the fight began, must match
    too (the overlay's live log can start over, and then game 1 fight 3 is another fight). Raises DataError when
    it can't be searched."""
    replay = read(path)
    fight = next((f for f in replay.fights if (f.combat.game, f.combat.number) == tuple(key[:2])), None)
    if fight is None:
        raise DataError("The log doesn't show both boards of that fight.")
    if len(key) > 2 and key[2] and fight.combat.time != key[2]:
        raise DataError("That fight is no longer in the game's log (the log started over).")
    if fight.duos is None and getattr(fight.combat, "teams_unread", False):
        raise DataError("The four boards of this Duos fight could not be read from the log, so its orders can't be compared.")
    cards, catalog, status = load()
    names = {**replay.names, **{card_id: info.name for card_id, info in cards.items()}}
    if fight.duos is None:
        setup, mine, combats = setup_fight(fight.combat, cards, catalog, names), 0, [fight.combat]
    else:
        duos = fight.duos
        setup, mine = setup_duos(duos, cards, catalog, names), 0 if duos.you_first else 1
        combats = [Combat(duos.game, duos.number, duos.time, *pair, turn=duos.turn) for pair in zip(duos.you, duos.opponent)]
    rough = [name for combat in combats for name in rough_cards(combat, cards, catalog, status, names)]
    return Fight(setup, mine, fight.duos is not None, fight.label(), list(dict.fromkeys(rough)))


def your_cards(fight):
    """Your minions in the order played."""
    shown = []
    for slot in your_board(fight.setup, fight.mine).slots:
        minion = fight.setup.minions[slot.minion]
        keywords = minion.keywords if slot.keywords is None else slot.keywords
        extras = (*sorted(str(k) for k in keywords or ()),
                  *sorted(str(a.get("name") or a.get("card") or "") for a in slot.attached or ()))
        shown.append(Card(slot.minion, fight.setup.card_ids.get(slot.minion, ""),
                          minion.attack if slot.attack is None else slot.attack,
                          minion.health if slot.health is None else slot.health, extras))
    return shown


# What the overlay shows of a finished search.
BETTER, ALREADY_BEST, NO_MATTER = "better", "already best", "no matter"
STRONGER, EXTRA = "stronger", "extra effects"    # the marks on one of several copies of a minion


def copy_marks(cards):
    """One mark per card ("" for none), only where a minion stands more than once: the copy with the higher stats
    (attack plus health, then attack) is marked STRONGER; when the copies' stats are the same, the copy with more
    keywords or attached things is marked EXTRA. Nothing is marked on a minion that stands once, and no stats are
    ever shown: the mark only tells which copy goes where."""
    marks = [""] * len(cards)
    places = {}
    for place, card in enumerate(cards):
        places.setdefault(card.name, []).append(place)
    for same in places.values():
        if len(same) < 2:
            continue
        power = {p: (cards[p].attack + cards[p].health, cards[p].attack) for p in same}
        if len(set(power.values())) > 1:
            for p in same:
                marks[p] = STRONGER if power[p] == max(power.values()) else ""
        elif len({cards[p].extras for p in same}) > 1:
            most = max(len(cards[p].extras) for p in same)
            if min(len(cards[p].extras) for p in same) < most:
                for p in same:
                    marks[p] = EXTRA if len(cards[p].extras) == most else ""
    return marks


@dataclass
class Answer:
    """A finished search in the few words the overlay has room for."""
    kind: str
    cards: list = field(default_factory=list)   # BETTER: your minions in the best order, left to right
    moved: tuple = ()                           # BETTER: the places (in that order) of the minions to pick up
    gain: str = ""                              # BETTER: how much better, in words (order_text.gain_text)
    marks: tuple = ()                           # BETTER: per minion in that order: "", STRONGER or EXTRA (copy_marks)


def answer_of(fight, view):
    """What the overlay shows of a finished search (None when it found nothing to show)."""
    if not view.finished or not view.rows or view.played is None:
        return None
    if view.orders == 1 or view.no_difference:
        return Answer(NO_MATTER)
    if view.played_best:
        return Answer(ALREADY_BEST)
    best, cards = view.rows[0], your_cards(fight)
    ordered = [cards[place] for place in best.order]
    return Answer(BETTER, ordered, tuple(moved(best.order)), gain_text(best, view.played), tuple(copy_marks(ordered)))


class Search:
    """Runs one question; the window reads `fight`, `view`, `seconds` and `finished` at any moment (each is only
    ever replaced whole) and may call stop()."""

    def __init__(self, path, key, find=find_fight, orders=best_orders):
        self.path, self.key = path, key
        self._find, self._orders = find, orders
        self.fight = None
        self.view = View(0, 0, 0)
        self.seconds = 0.0
        self.finished = self.stopped = False

    def stop(self):
        self.stopped = True

    def run(self):
        self.fight = self._find(self.path, self.key)
        started = time.monotonic()
        for view in self._orders(self.fight.setup, self.fight.mine, stop=lambda: self.stopped):
            self.seconds = time.monotonic() - started
            self.view = view
        self.finished = self.view.finished
