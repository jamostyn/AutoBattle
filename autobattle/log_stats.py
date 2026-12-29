"""A card's base stats and tier as the game gives them in one game, when they differ from the card file.

The game can change a card's stats without a new card file (a card's new
copies then have other stats or another tier than the card file gives). The log reader counts what new copies are created with
(game_log.LogReader.base_stats, kept on each combat); this module puts those values into a fight's minion
templates, so minions made during the fight (reborn, summons, copies made from the card) and the tier used
for damage follow the game. Boards themselves already come from the log. No window, no files.
"""

from dataclasses import replace


def differences(base_stats, cards):
    """[(card id, (attack, health, tier) in the log, the same in the card file)] where they differ;
    cards the card file lacks are left out."""
    found = []
    for card_id, logged in sorted(base_stats.items()):
        info = cards.get(card_id)
        if info is None:
            continue
        filed = (info.attack, info.health, info.tier)
        if tuple(logged) != filed:
            found.append((card_id, tuple(logged), filed))
    return found


def describe(card_id, logged, filed, cards):
    """One line for the card-data problems list."""
    name = cards[card_id].name if card_id in cards else card_id
    return (f"{name} ({card_id}): the game log says {logged[0]}/{logged[1]} tier {logged[2]}, "
            f"the card file says {filed[0]}/{filed[1]} tier {filed[2]}; using the log")


def patched(minions, card_ids, base_stats, cards):
    """(a copy of minions with the log's attack, health and tier for each differing card that has a
    minion here, the lines describing what was used). minions and the Minion objects in it are not changed."""
    out, notes = dict(minions), []
    for card_id, logged, filed in differences(base_stats, cards):
        name = card_ids.get(card_id)
        if name not in out:
            continue
        attack, health, tier = logged
        out[name] = replace(out[name], attack=attack, health=health, tier=tier)
        notes.append(describe(card_id, logged, filed, cards))
    return out, notes
