"""Turning a combat read from the game log into warbands, using the library's
card id -> minion lookup. Also: where the game keeps its logs."""

import platform
from pathlib import Path

from . import vocabulary as V
from .card_file import VARIANT_SEP, acts_in_combat, minion_from_card, player_card_from_card, variant_info
from .game_log import LOG_KEYWORDS
from .models import DataError, Minion, Slot, Warband

# Default log folders. The Mac one is where the game puts them; the
# Windows one is the game's usual install folder (its `Logs` subfolder is confirmed in public
# tracker source; the default drive is not, and other drives are not searched).
LOG_FOLDERS = {
    "Darwin": [Path("/Applications/Hearthstone/Logs")],
    "Windows": [Path("C:/Program Files (x86)/Hearthstone/Logs"),
                Path("C:/Program Files/Hearthstone/Logs")],
}
LOG_NAME = "Power.log"

# The ONE setting for where the game writes its logs: the folder(s) named in the
# git-ignored file log_folder.local.txt (project root; one folder per line; the
# game's `Logs` folder, e.g. D:\Games\Hearthstone\Logs). Present: used instead of
# the guesses above. Absent or empty: the guesses.
LOG_FOLDER_FILE = Path(__file__).resolve().parent.parent / "log_folder.local.txt"


def game_log_folders():
    """The game's log folders: named in log_folder.local.txt, else LOG_FOLDERS' guesses."""
    try:
        lines = LOG_FOLDER_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    named = [Path(line.strip()).expanduser() for line in lines if line.strip()]
    return named or LOG_FOLDERS.get(platform.system(), [])


def find_logs(folders=None):
    """Every Power.log in the log folders, newest first. The game writes one
    folder per session, each with its own Power.log."""
    if folders is None:
        folders = game_log_folders()
    found = []
    for folder in map(Path, folders):
        if folder.is_dir():
            found += [p for p in folder.glob(f"*/{LOG_NAME}") if p.is_file()]
            found += [p for p in [folder / LOG_NAME] if p.is_file()]
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


def unmapped_cards(sides, library):
    """Card ids in these logged sides with no library minion matched to them yet."""
    cards = {m.card_id for side in sides for m in [*side.minions, *side.hand]}
    return sorted(c for c in cards if library.card_ids.get(c) not in library.minions)


def auto_match(sides, library, cards, wanted_ids=()):
    """Create and match a library minion from the card file for every
    unmatched minion card in these sides. Saves. Returns the new names;
    cards missing from the file stay unmatched (matched by hand).
    wanted_ids: card ids to create as player cards even if their text does
    not look like it acts in combat (e.g. the effect catalog's)."""
    made = [minion_from_card(cards[c], library).name for c in unmapped_cards(sides, library)
            if c in cards and cards[c].card_type == "MINION"]
    cards = {**cards, **_resolve_variants(sides, cards)}
    # Player cards too, if the card file has rules text for them (cards
    # without text are the game's own bookkeeping).
    wanted = [(e["card"], e["kind"], cards.get(e["card"]) and cards[e["card"]].text)
              for side in sides for e in side.player_cards]
    # Attached cards only if their text acts in combat (others are buffs).
    wanted += [(a["card"], V.ATTACHED, a["card"] in cards and
                (a["card"] in wanted_ids or acts_in_combat(cards[a["card"]])))
               for side in sides for m in [*side.minions, *side.hand] for a in m.attached]
    for card, kind, useful in wanted:
        if useful and library.player_card_ids.get(card) not in library.player_cards:
            made.append(player_card_from_card(cards[card], kind, library).name)
    if made:
        library.save()
    return made


def minion_from_log(logged, name, library):
    """A new library minion copied from what the log shows (name, tier, stats,
    keywords; effects are not in the log), matched to its card id and saved."""
    taken = name.strip() or logged.card_id
    if taken in library.minions:
        taken = f"{taken} ({logged.card_id})"
    minion = Minion(name=taken, tier=logged.tier, attack=logged.attack,
                    health=max(logged.health, 1), keywords=list(logged.keywords))
    library.put_minion(minion)
    library.card_ids[logged.card_id] = minion.name
    library.save()
    return minion


def _slot_keywords(logged, minion):
    """Keywords from the log, plus the minion's own keywords the log cannot
    show (e.g. cleave, which the game has no tag for)."""
    unseen = [k for k in minion.keywords if k not in LOG_KEYWORDS.values()]
    return list(logged.keywords) + [k for k in unseen if k not in logged.keywords]


def _resolve_variants(sides, cards):
    """Re-key each logged player card that names a variant (by card number)
    to "<card id>/<made card id>", so each variant gets its own library
    player card and catalog entry. Changes the entries in place; does
    nothing for a variant the card file lacks. Returns the variants' CardInfo."""
    by_number = {info.dbf_id: card for card, info in cards.items() if info.dbf_id}
    made = {}
    for side in sides:
        for entry in side.player_cards:
            made_card = by_number.get(entry.get("variant"))
            if made_card and entry["card"] in cards:
                info = variant_info(entry["card"], made_card, cards)
                entry.pop("variant")
                entry["card"], entry["name"] = info.card_id, info.name
                made[info.card_id] = info
            elif VARIANT_SEP in entry["card"]:   # re-keyed by an earlier look at the same fight
                card, _, made_card = entry["card"].partition(VARIANT_SEP)
                if card in cards and made_card in cards:
                    made[entry["card"]] = variant_info(card, made_card, cards)
    return made


def _named(entries, names):
    """Imported card entries with a readable name added (card id if unknown).
    A variant number left over (no card file) is dropped."""
    return [{"card": e["card"], "name": names.get(e["card"], e["card"]),
             **{k: v for k, v in e.items() if k not in ("card", "variant")}} for e in entries]


def _linked(entries, library):
    """Player card entries, each linked to its library player card if one is matched."""
    for entry in entries:
        name = library.player_card_ids.get(entry["card"])
        if name in library.player_cards:
            entry["player_card"] = name
    return entries


def _attached(logged, library, names):
    """Attached entries; a copied deathrattle's card id becomes its library
    minion's name (dropped if that card is not matched)."""
    entries = _linked(_named(logged.attached, names), library)
    for entry in entries:
        if "copies" in entry:
            name = library.card_ids.get(entry.pop("copies"))
            if name in library.minions:
                entry["copies"] = name
    return entries


def _slot(logged, library, names):
    made_of_parts = logged.creation if logged.creation in library.minions else None
    minion = library.minions[made_of_parts or library.card_ids[logged.card_id]]
    # A minion at 0 health has already lost this fight; keep it at 1 so the board loads.
    return Slot(minion.name, attack=logged.attack, health=max(logged.health, 1),
                keywords=_slot_keywords(logged, minion), values=list(logged.values) or None,
                attached=_attached(logged, library, names) or None)


def to_warband(side, name, library, names=None):
    """One logged side as a warband: board, hand, player cards, attachments.
    names: card id -> name for the imported cards. Raises DataError if a
    minion card is not matched."""
    names = names or {}
    missing = unmapped_cards([side], library)
    if missing:
        raise DataError("These game cards are not matched to a minion yet: " + ", ".join(missing))
    return Warband(name=name, tier=side.tier,
                   slots=[_slot(m, library, names) for m in side.minions[:V.BOARD_SIZE]],
                   hand=[_slot(m, library, names) for m in side.hand[:V.HAND_SIZE]],
                   extras=_linked(_named([e for e in side.player_cards if not e.get("locked")], names), library),
                   gems=list(side.gems) if any(side.gems) else None,
                   spell_bonus=list(side.spell_bonus) if any(side.spell_bonus) else None,
                   hero_health=max(side.hero_health - side.hero_armor, 0) if side.hero_card else None,
                   hero_damage=side.hero_damage if side.hero_card else None)


def import_combat(combat, library, label, names=None):
    """Save both sides of a combat as warbands '<label> (you)' and '<label> (opponent)'.
    Existing warbands with those names are replaced. Returns the two names."""
    saved = []
    for who, side in (("you", combat.you), ("opponent", combat.opponent)):
        warband = to_warband(side, f"{label} ({who})", library, names)
        warband.build = combat.build
        old = warband.name if warband.name in library.warbands else None
        library.put_warband(warband, old_name=old)
        saved.append(warband.name)
    library.save()
    return saved
