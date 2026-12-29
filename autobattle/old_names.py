"""Warbands keep working when a card is renamed or leaves the card file.

A warband stores a minion's NAME (``library.json``), and the names of catalog minions come from the card file,
so new card data can leave a saved warband pointing at nothing. The app therefore remembers every catalog name
it has seen, with the card behind it (``card_names.json`` in the app's own state folder). When something the user
made uses a name that is gone, a catalog minion with the old name is made in memory: the same card as it is now
if it was renamed, the last known version if the card is gone. ``library.json`` is never changed by this. No window.
"""

import json
from dataclasses import asdict, fields, replace

from . import compat
from .card_effects import apply_catalog
from .card_file import CardInfo, minion_from_card
from .models import DataError, effect_parts

FILE_NAME = "card_names.json"


def used_names(library):
    """Every minion name the user's own warbands, minions and player cards point at, with who uses it."""
    users = {}
    for warband in library.warbands.values():
        for slot in warband.every_slot():
            # A copied deathrattle in an attached card names its minion too (importer.py).
            for name in (slot.minion, *(a["copies"] for a in slot.attached or () if a.get("copies"))):
                users.setdefault(name, f"warband {warband.name!r}")
    own = [m for m in library.minions.values() if m.name not in library.catalog]
    for item in [*own, *library.player_cards.values()]:
        for effect in effect_parts(item.effects):
            for name in filter(None, [effect.get("minion"), *(effect.get("parts") or ())]):
                users.setdefault(name, repr(item.name))
    return users


def _read(file):
    """name -> {"card": CardInfo fields, "effects": its effect catalog entry or None}; {} when there is no file.
    A damaged file is set aside. Fields this app doesn't know (a newer app wrote them) are passed over.
    OSError: it can't be read now."""
    known = {f.name for f in fields(CardInfo)}
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
        return {name: {"card": asdict(CardInfo(**{k: v for k, v in entry["card"].items() if k in known})),
                       "effects": entry["effects"]} for name, entry in raw.items()}
    except FileNotFoundError:
        return {}
    except (ValueError, TypeError, AttributeError, KeyError):
        aside, number = file.with_name(file.name + ".bad"), 2
        while aside.exists():
            aside, number = file.with_name(f"{file.name}.bad{number}"), number + 1
        compat.replace_file(file, aside)
        return {}


def _remember(file, today):
    """Add or bring up to date these names; every other name stays known for good."""
    file.parent.mkdir(parents=True, exist_ok=True)
    with compat.only_one(file.with_name(file.name + ".lock")):   # another open copy may be adding names too
        seen = _read(file)
        if seen | today != seen:
            part = file.with_name(file.name + ".part")
            part.write_text(json.dumps(seen | today), encoding="utf-8")
            compat.replace_file(part, file)


def keep_old_names(library, cards, catalog, file):
    """Call once the catalog minions are in the library. Makes the missing old names (in memory, marked as catalog
    so they are never saved) and remembers today's names. -> plain sentences about what was found."""
    if not library.catalog:
        return []   # no card data: nothing is known about any name
    try:
        seen = _read(file)
    except OSError:
        seen = {}
    today = {name: {"card": asdict(replace(cards[card], text="")), "effects": catalog.get(card)}
             for card, name in library.card_ids.items() if name in library.catalog and card in cards}
    lines = []
    for name, user in used_names(library).items():
        old = seen.get(name)
        if name in library.minions:
            if name in today and old and old["card"]["card_id"] != today[name]["card"]["card_id"]:
                lines.append(f"{user} uses {name!r}, which is now the name of a different card.")
                del today[name]   # keep the old card known for as long as the name is used
        elif old:
            lines.append(_bring_back(library, cards, catalog, name, old, user))
    try:
        _remember(file, today)
    except OSError:
        pass   # busy or not writable: the next start tries again
    return lines


def _bring_back(library, cards, catalog, name, old, user):
    """pool=False throughout: a minion under an old name is never drawn at random in a fight."""
    info = CardInfo(**old["card"])
    card, now = info.card_id, library.card_ids.get(info.card_id)
    if card in cards and now in library.minions:
        library.minions[name] = replace(library.minions[now], name=name, pool=False)
        library.catalog.add(name)
        return f"{name!r} is now called {now!r}; {user} uses it under the old name."
    before, how = set(library.minions), "as it last was"
    try:
        minion_from_card(replace(info, pool=False), library, name=name)
        entry = catalog.get(card) or old["effects"]
        if entry:
            apply_catalog(library, cards, {card: entry})
    except (DataError, KeyError, TypeError):
        how = "without its effects, which can't be used any more"
    finally:
        library.catalog |= set(library.minions) - before
        if now is not None:
            library.card_ids[card] = now   # the user's own minion for this card keeps its match
    return f"{name!r} is no longer in the card data; {user} uses it {how}."
