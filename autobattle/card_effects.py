"""The effect catalog: effects written for game cards, by card id.

The catalog holds real card effects, so it lives only in the private
data/effects/ folder (git-ignored); this module knows the format, not any
card. Format: docs/DATA_FORMATS.md ("Effect catalog"). Import uses it to
fill in effects for library minions and player cards made from the card
file. A card that already has effects is never changed, so your own edits
always win.
"""

import copy
import json
from dataclasses import replace
from pathlib import Path

from . import vocabulary as V
from .card_file import RACE_TYPES, VARIANT_SEP, minion_from_card
from .library import Library
from .models import DataError, Minion, validate_effect
from .card_data_files import EFFECTS, STATUS
from .paths import card_data_file

CATALOG_PATH = card_data_file(EFFECTS.place)
# In a catalog summon, the minion is named by game card id, since library
# names are the user's. Turned into "minion" when the effect is applied.
MINION_CARD = "minion_card"
# An entry for an attached card may say it carries a copy of another card's
# deathrattles, that card named by number in one of its values (1-3).
COPIES_DEATHRATTLE_OF = "copies_deathrattle_of"
# An entry may hold effects that need a newer app beside plain "effects": an app that can run them uses them,
# any other the plain ones (apps up to 0.1.7 don't know the key and read only "effects").
NEWER_EFFECTS = "newer_effects"
OLDER_EFFECTS = "older_effects"   # where a loaded entry keeps the plain ones (never in the file)
# A combined summon names its parts by game card id; turned into "parts".
PARTS_CARDS = "parts_cards"


def _library_name(card_id, wanted, library, cards):
    """The library minion for a game card, created from the card file if missing."""
    name = library.card_ids.get(wanted)
    if name not in library.minions:
        if wanted not in cards:
            raise DataError(f"Effect catalog, card {card_id}: names {wanted}, which is not in the card file.")
        name = minion_from_card(cards[wanted], library).name
    return name


def combined_minion(named, partner, library):
    """The library minion made of two parts: the named part's card, both
    parts' stats, types, keywords and effects. Added or updated; not saved."""
    name = f"{named.name}{V.PART_JOIN}{partner.name}"
    minion = Minion(name=name, tier=max(named.tier, partner.tier), attack=named.attack + partner.attack,
                    health=named.health + partner.health,
                    types=list(dict.fromkeys([*named.types, *partner.types])),
                    keywords=list(dict.fromkeys([*named.keywords, *partner.keywords])),
                    effects=[*named.effects, *partner.effects], pool=False)
    library.put_minion(minion, old_name=name if name in library.minions else None)
    return minion


def build_creations(sides, library, cards, catalog):
    """Each logged minion made of two parts gets its combined library minion
    (parts made from the card file and given catalog effects first); its
    name goes in the logged minion's `creation`. Returns how many. Not saved."""
    by_number = {info.dbf_id: card for card, info in cards.items() if info.dbf_id}
    made = [m for side in sides for m in [*side.minions, *side.hand]
            if len(m.parts) == 2 and all(by_number.get(n) in cards for n in m.parts)]
    if not made:
        return 0
    for m in made:
        for number in m.parts:
            _library_name(m.card_id, by_number[number], library, cards)
    apply_catalog(library, cards, catalog)  # the parts' own effects
    for m in made:
        partner, named = (library.minions[library.card_ids[by_number[n]]] for n in m.parts)
        m.creation = combined_minion(named, partner, library).name
    return len(made)


def add_pool(library, cards):
    """A library minion for every shop-pool minion in the card file that has
    none, so random "from the pool" effects can pick any of them. Returns
    the new names. Not saved."""
    return [minion_from_card(info, library).name for card, info in sorted(cards.items())
            if info.card_type == "MINION" and info.pool and not info.golden
            and library.card_ids.get(card) not in library.minions]


def load_catalog(path=CATALOG_PATH):
    """card id -> {"effects": [...], "keywords": [...]}. An entry may be given
    as just a list of effects. {} when there is no catalog."""
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        cards = raw["cards"]
        if not isinstance(cards, dict):
            raise ValueError('"cards" must map card ids to entries')
        return {card_id: _entry(entry) for card_id, entry in cards.items()}
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise DataError(f"Could not read the effect catalog {path}: {err}") from err


STATUS_PATH = card_data_file(STATUS.place)  # private: card id -> "approx" / "partial"


def load_status(path=STATUS_PATH):
    """Card id -> "approx" / "partial": the cards the simulator handles only roughly. {} if no file."""
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError) as err:
        raise DataError(f"Could not read the card status file {path}: {err}") from err


def _entry(entry):
    """One catalog entry in full form."""
    if isinstance(entry, list):
        entry = {"effects": entry}
    if not isinstance(entry, dict) or not isinstance(entry.get("effects", []), list) \
            or not isinstance(entry.get("keywords", []), list) \
            or entry.get(COPIES_DEATHRATTLE_OF, 1) not in V.COUNTERS:
        raise ValueError(f"an entry must be a list of effects or {{effects, keywords}}: {entry!r}")
    full = {"effects": entry.get("effects", []), "keywords": entry.get("keywords", [])}
    if NEWER_EFFECTS in entry:   # kept apart: an app that can't run them goes back to "effects" (fitting_catalog)
        if not isinstance(entry[NEWER_EFFECTS], list):
            raise ValueError(f"{NEWER_EFFECTS} must be a list: {entry!r}")
        full[OLDER_EFFECTS], full["effects"] = full["effects"], entry[NEWER_EFFECTS]
    if COPIES_DEATHRATTLE_OF in entry:
        full[COPIES_DEATHRATTLE_OF] = entry[COPIES_DEATHRATTLE_OF]
    return full


def resolve_copies(sides, library, cards, catalog):
    """For each attached card whose catalog entry copies a deathrattle, find
    the copied card by the number in its values, make sure a library minion
    exists for it (from the card file), and note it on the entry as
    "copies": card id. Returns how many were resolved. Not saved."""
    by_number = {info.dbf_id: card for card, info in cards.items() if info.dbf_id}
    resolved = 0
    for side in sides:
        for minion in [*side.minions, *side.hand]:
            for entry in minion.attached:
                spot = catalog.get(entry["card"], {}).get(COPIES_DEATHRATTLE_OF)
                values = entry.get("values", [])
                copied = by_number.get(values[spot - 1]) if spot and len(values) >= spot else None
                if copied is None or cards[copied].card_type != "MINION":
                    continue
                if library.card_ids.get(copied) not in library.minions:
                    minion_from_card(cards[copied], library)
                entry["copies"] = copied
                resolved += 1
    return resolved


def _resolved(card_id, effects, library, cards):
    """The catalog effects in library form: summoned cards become library
    minion names (created from the card file when missing). Checked."""
    def resolve(effect):
        summoned = effect.pop(MINION_CARD, None)
        if summoned is not None:
            name = library.card_ids.get(summoned)
            if name not in library.minions:
                if summoned not in cards:
                    raise DataError(f"Effect catalog, card {card_id}: summons {summoned}, "
                                    "which is not in the card file.")
                name = minion_from_card(cards[summoned], library).name
            effect["minion"] = name
        part_cards = effect.pop(PARTS_CARDS, None)
        if part_cards is not None:
            effect["parts"] = [_library_name(card_id, c, library, cards) for c in part_cards]
        if isinstance(effect.get("effect"), dict):  # an effect a grant gives
            resolve(effect["effect"])

    done = []
    for effect in copy.deepcopy(effects):
        resolve(effect)
        try:
            validate_effect(effect)
        except DataError as problem:
            raise DataError(f"Effect catalog, card {card_id}: {problem}") from None
        done.append(effect)
    return done


GROUP_FIELDS = ("group", "type", "event_type")   # effect fields that name a minion type or a minion


def _parts(effects):
    """Every effect in a list and those inside them (one a grant gives, one for each summon with no room)."""
    for effect in effects:
        yield effect
        yield from _parts([effect[k] for k in ("effect", V.OVERFLOW) if isinstance(effect.get(k), dict)])


def _unusable(library, cards, catalog):
    """Card id -> one sentence, for every entry whose effects or keywords this app can't use, minion or not.
    Also finds what the engine would run without doing anything: a group no minion belongs to (card data
    newer than the app). May add minions the effects summon. Not saved."""
    names = {info.name for info in cards.values()}
    known = {V.EVERY_MINION, *library.types, *RACE_TYPES.values(), *names, *(n + V.GOLDEN_SUFFIX for n in names)}
    found = {}
    for card_id, entry in catalog.items():
        try:
            _resolved(card_id, entry["effects"], library, cards)
            for word in entry["keywords"]:
                if word not in V.KEYWORDS:
                    raise DataError(f"Effect catalog, card {card_id}: unknown keyword {word!r}.")
            for effect in _parts(entry["effects"]):
                for field in GROUP_FIELDS:
                    if effect.get(field, V.EVERY_MINION) not in known:
                        raise DataError(f"Effect catalog, card {card_id}: no minions called {effect[field]!r}.")
        except DataError as problem:
            found[card_id] = str(problem)
        except (KeyError, TypeError, ValueError, AttributeError) as problem:   # an effect not even shaped like one
            found[card_id] = f"Effect catalog, card {card_id}: {type(problem).__name__}: {problem}"
    return found


def catalog_problems(library, cards, catalog):
    """One sentence for every entry this app can't use (apply_catalog looks only at cards the library has)."""
    return list(_unusable(library, cards, catalog).values())


def fitting_catalog(cards, catalog):
    """The catalog in which an entry whose newer effects this app can't run has its older ones instead."""
    both = {card_id: entry for card_id, entry in catalog.items() if OLDER_EFFECTS in entry}
    if not cards or not both:
        return catalog
    old = {card_id: {**both[card_id], "effects": both[card_id][OLDER_EFFECTS]}
           for card_id in _unusable(Library(Path("(not saved)")), cards, both)}
    return {**catalog, **old}


def usable_catalog(cards, catalog):
    """(the catalog with every entry this app can't use emptied, {card id: why}). A fight with such a card
    is then still simulated, the card without its effect; whoever loads the catalog for fights calls this and
    says which cards (status_with_missing, Help > Card data problems). Emptied, not removed: a variant's entry
    that is gone would fall back to the plain card's. Without a card file nothing can be checked."""
    if not cards:
        return catalog, {}
    catalog = fitting_catalog(cards, catalog)
    problems = _unusable(Library(Path("(not saved)")), cards, catalog)
    return {**catalog, **{card_id: {"effects": [], "keywords": []} for card_id in problems}}, problems


def status_with_missing(status, problems):
    """The status table (load_status) with the cards `usable_catalog` emptied marked "missing"."""
    return {**status, **{card_id.split(VARIANT_SEP)[0]: "missing" for card_id in problems}}


def apply_catalog(library, cards, catalog):
    """Give catalog effects to every library minion and player card matched
    to a catalog card id that has no effects yet, and add catalog keywords
    a minion lacks (keywords the game log has no tag for, e.g. cleave).
    Nothing is ever removed. Not saved. Returns the names that changed."""
    filled = []
    # A player card keyed "<card>/<variant>" uses its own entry, else the plain card's.
    variants = {key: catalog[key.split(VARIANT_SEP)[0]] for key in library.player_card_ids
                if VARIANT_SEP in key and key not in catalog and key.split(VARIANT_SEP)[0] in catalog}
    for card_id, entry in {**catalog, **variants}.items():
        effects, keywords = entry["effects"], entry["keywords"]
        for word in keywords:
            if word not in V.KEYWORDS:
                raise DataError(f"Effect catalog, card {card_id}: unknown keyword {word!r}.")
        minion = library.minions.get(library.card_ids.get(card_id))
        if minion is not None and minion.name in library.catalog:
            minion = None  # catalog minions were filled when they were made
        player = library.player_cards.get(library.player_card_ids.get(card_id))
        if player is not None and keywords:
            raise DataError(f"Effect catalog, card {card_id}: a player card has no keywords.")
        for item, put in ((minion, library.put_minion), (player, library.put_player_card)):
            if item is None:
                continue
            changes = {}
            if effects and not item.effects:
                changes["effects"] = _resolved(card_id, effects, library, cards)
            missing = [k for k in keywords if k not in item.keywords]
            if missing:
                changes["keywords"] = list(item.keywords) + missing
            if changes:
                put(replace(item, **changes), old_name=item.name)
                filled.append(item.name)
    return filled
