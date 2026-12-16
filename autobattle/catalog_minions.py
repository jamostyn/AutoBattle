"""The card catalog as library minions: every Battlegrounds minion in the card file, in memory.

The Minions list, the warband picker and the battle all read ``library.minions`` by name, so the
catalog is put there once at start: one minion per card (normal and golden), with the effects the
effect catalog gives it. They are marked in ``library.catalog``; the library never saves them (the
card file stays their one home) and refuses to change or delete them. A user copies one to get an
editable custom minion. No window here; ``gui/app.py`` calls it after the library loads.

Names: the card's name (golden: " (golden)" added). When two catalog cards share a name, or a
custom minion already has it, the card id is added so every name stays one minion and stays the
same from run to run. Older sets' copies of a card the Battlegrounds set also has (same name,
same golden-ness), and reprints of one old card (the one Battlegrounds links to is kept) are marked in ``library.catalog_copies``: the Minions list hides them by default,
like golden ones; warbands and logs still use them. A card already matched to a library minion (a custom one made earlier by an
import) is not added again.
"""

from collections import Counter

from . import card_art
from .card_effects import apply_catalog, load_catalog, usable_catalog
from .card_file import load_cards, minion_from_card
from .models import DataError
from .old_names import keep_old_names
from . import vocabulary as V


def is_golden(info):
    return info.golden or info.card_id.endswith(card_art.GOLDEN_SUFFIX)


def catalog_cards(cards):
    """The Battlegrounds minion cards of a card file, by id."""
    return {i: c for i, c in sorted(cards.items()) if c.battlegrounds and c.card_type == "MINION"}


def other_copies(wanted):
    """Card ids that repeat another card of the same name (golden or not) from an older set: outside the
    Battlegrounds set while a Battlegrounds-set card has the name; or, when none does, every one not linked
    to a Battlegrounds golden twin (the cards Battlegrounds uses; several linked ones are different cards
    and all stay); with none linked, all but the shortest id (CORE_, VAN_ and prologue reprints are longer)."""
    groups = {}
    for card_id, info in wanted.items():
        groups.setdefault((info.name, is_golden(info)), []).append(card_id)
    copies = set()
    for ids in groups.values():
        if any(wanted[i].bg_set for i in ids):
            copies.update(i for i in ids if not wanted[i].bg_set)
        elif any(wanted[i].bg_linked for i in ids):   # several linked ones are different cards: all stay
            copies.update(i for i in ids if not wanted[i].bg_linked)
        elif len(ids) > 1:
            kept = min(ids, key=lambda i: (len(i), i))
            copies.update(i for i in ids if i != kept)
    return copies


def add_catalog_minions(library, cards, effects):
    """Put every catalog minion in the library (not saved) and mark it. ``cards``: card id ->
    CardInfo; ``effects``: the effect catalog (card_effects.load_catalog). Returns the problems
    found in effect entries (plain sentences; those minions are added without effects)."""
    wanted = catalog_cards(cards)
    shared = Counter((c.name, is_golden(c)) for c in wanted.values())
    before = set(library.minions)
    problems = []
    try:
        for card_id, info in wanted.items():
            if library.card_ids.get(card_id) in library.minions:
                continue
            golden = is_golden(info)
            end = V.GOLDEN_SUFFIX if golden else ""
            name = info.name
            if shared[(info.name, golden)] > 1 or name + end in library.minions:
                name = f"{name} ({card_id})"
            while name + end in library.minions:   # the user has a minion of exactly that name too
                name += " (card)"
            minion_from_card(info, library, name=name + end)
        for card_id, entry in effects.items():  # one at a time: a bad entry leaves only its own minion plain
            try:
                apply_catalog(library, cards, {card_id: entry})  # may add minions its effects summon
            except DataError as problem:
                problems.append(str(problem))
    finally:  # whatever happens (also in the first loop), unmarked (= saveable) catalog minions must not be left behind
        library.catalog = set(library.minions) - before
        library.catalog_golden = {library.card_ids[i] for i, c in wanted.items()
                                  if is_golden(c) and library.card_ids.get(i) in library.catalog}
        library.catalog_copies = {library.card_ids[i] for i in other_copies(wanted)
                                  if library.card_ids.get(i) in library.catalog}
    return problems


def add_from_card_data(library, names_file):
    """The same from the app's own card data (paths.card_data_file) -> the problems list. Nothing is
    added when there is no card file: the window already says card data is missing. Names that the user's
    warbands use and the card data no longer has are kept working (old_names.py; ``names_file`` remembers them)."""
    cards = load_cards()
    if not cards:
        return []
    effects, unusable = usable_catalog(cards, load_catalog())
    return list(unusable.values()) + add_catalog_minions(library, cards, effects) + keep_old_names(library, cards, effects, names_file)
