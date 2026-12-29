"""Reading a card file in HearthstoneJSON's `cards.json` format.

The file holds real card data, so it lives only in the private data/cards/
folder (git-ignored); this module knows the format, not any card. Without
the file the app still works: game cards are then matched by hand.
"""

import json
import re
import urllib.request
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import vocabulary as V
from .compat import replace_file, tls_context
from .game_log import LOG_KEYWORDS
from .models import DataError, Minion, PlayerCard
from .card_data_files import CARDS
from .paths import CARD_DATA_DIR, card_data_file

DEFAULT_PATH = card_data_file(CARDS.place)
SOURCE_URL = "https://api.hearthstonejson.com/v1/latest/enUS/cards.json"
# One card file per game version (build number), for comparing versions.
BUILDS_DIR = CARD_DATA_DIR / "cards" / "builds"   # the user's own downloads: never in a synced version
BUILD_URL = "https://api.hearthstonejson.com/v1/{build}/enUS/cards.json"

# Card file race -> library minion type. "ALL" means every type.
RACE_TYPES = {
    "BEAST": "Beast", "DEMON": "Demon", "DRAGON": "Dragon", "ELEMENTAL": "Elemental",
    "MECHANICAL": "Mech", "MURLOC": "Murloc", "PIRATE": "Pirate", "UNDEAD": "Undead",
    "NAGA": "Naga", "QUILBOAR": "Quilboar", "ABERRATION": "Aberration",
}
ALL_RACES = "ALL"
# Rules-text words that mean an attached card does something in combat. An
# attached card without them is a stat or keyword buff, already in the
# numbers the import reads, so no library card is made for it.
ACTS_IN_COMBAT = re.compile(r"Deathrattle|Avenge|Start of Combat|Whenever|After|Rally", re.I)
UNLOCKS = re.compile(r"unlocks\s+on\s+Turn\s+(\d+)", re.IGNORECASE)


def unlock_turn(info):
    """The turn a card says it unlocks on ("Unlocks on Turn 7"); 0 if it says none."""
    found = UNLOCKS.search(re.sub(r"<[^>]+>|\[x\]", "", info.text))
    return int(found.group(1)) if found else 0


def acts_in_combat(info):
    return bool(ACTS_IN_COMBAT.search(re.sub(r"<[^>]+>", "", info.text)))


@dataclass
class CardInfo:
    """The parts of one card the simulator uses."""
    card_id: str
    name: str
    card_type: str
    tier: int
    attack: int
    health: int
    races: list
    mechanics: list
    text: str
    golden: bool
    battlegrounds: bool = False  # a Battlegrounds card (has a tier or is in that set)
    dbf_id: int = 0              # the card's number, used where the game log names a card by number
    pool: bool = False           # a minion the shop offers (not a token or golden copy)
    bg_set: bool = False         # in the Battlegrounds set itself (not an older set's card with a tier)
    bg_linked: bool = False      # has a Battlegrounds golden (or normal) twin: the copy Battlegrounds uses


def _info(raw):
    tier = raw.get("techLevel") or V.MIN_TIER
    return CardInfo(
        card_id=raw["id"], name=raw.get("name", raw["id"]), card_type=raw.get("type", ""),
        tier=min(max(int(tier), V.MIN_TIER), V.MAX_TIER),
        attack=max(int(raw.get("attack", 0)), 0), health=max(int(raw.get("health", 1)), 1),
        races=list(raw.get("races", [])), mechanics=list(raw.get("mechanics", [])),
        text=raw.get("text", ""), golden="battlegroundsNormalDbfId" in raw,
        battlegrounds="techLevel" in raw or raw.get("set") == "BATTLEGROUNDS",
        dbf_id=int(raw.get("dbfId", 0) or 0), pool=bool(raw.get("isBattlegroundsPoolMinion")),
        bg_set=raw.get("set") == "BATTLEGROUNDS",
        bg_linked="battlegroundsPremiumDbfId" in raw or "battlegroundsNormalDbfId" in raw)


_read = {}   # path -> ((modified time, size), cards): the card file is read again only when it changed


def load_cards(path=DEFAULT_PATH):
    """card id -> CardInfo. {} when there is no file (cards are matched by hand). The same file is read
    once (the Minions list and the start-up both ask); callers must not change what they get."""
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        if _read.get(path, (None,))[0] == stamp:
            return _read[path][1]
        raw_cards = json.loads(path.read_text(encoding="utf-8"))
        cards = {raw["id"]: _info(raw) for raw in raw_cards if "id" in raw}
        _read.clear()   # one file at a time: the cards are big
        _read[path] = (stamp, cards)
        return cards
    except (OSError, ValueError, TypeError, KeyError) as err:
        raise DataError(f"Could not read the card file {path}: {err}. "
                        f"Download it again from {SOURCE_URL}") from err


# --- Game versions ------------------------------------------------------------
def build_path(build, folder=BUILDS_DIR):
    return Path(folder) / f"{int(build)}.json"


def saved_builds(folder=BUILDS_DIR):
    """Build numbers that have a card file saved, oldest first."""
    folder = Path(folder)
    return sorted(int(p.stem) for p in folder.glob("*.json") if p.stem.isdigit()) if folder.is_dir() else []


def _fetch(url):
    # The site refuses Python's default user agent (HTTP 403), so name the app.
    request = urllib.request.Request(url, headers={"User-Agent": "AutoBattle card file reader"})
    with urllib.request.urlopen(request, timeout=120, context=tls_context()) as response:
        return response.read()


def download_build(build, folder=BUILDS_DIR, fetch=_fetch):
    """Save the card file for one game build. Checks it reads as a card file
    before replacing anything. Returns the path. fetch(url) -> bytes is
    swappable so tests never touch the network."""
    url = BUILD_URL.format(build=int(build))
    try:
        data = fetch(url)
        cards = json.loads(data)
        if not isinstance(cards, list) or not any(isinstance(c, dict) and "id" in c for c in cards):
            raise ValueError("not a list of cards")
    except (OSError, ValueError) as err:
        raise DataError(f"Could not download the card file for build {build} from {url}: {err}") from err
    path = build_path(build, folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".part")
    temp.write_bytes(data)
    replace_file(temp, path)  # a half-written file never takes the real name
    return path


def plain_text(text):
    """Rules text without the card file's markup (<b>, [x], line breaks)."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>|\[x\]", "", text)).strip()


@dataclass
class CardChange:
    """How one card differs between two game versions."""
    card_id: str
    name: str
    changes: list = field(default_factory=list)  # plain lines, e.g. "attack 3 -> 4"


# CardInfo fields compared between versions, with the word shown for each.
COMPARED = (("name", "name"), ("tier", "tier"), ("attack", "attack"), ("health", "health"),
            ("races", "types"), ("mechanics", "mechanics"), ("text", "text"))


def compare_cards(old, new, only=None):
    """Changes between two card files (card id -> CardInfo), Battlegrounds
    cards only. only: a set of card ids to limit it to (e.g. your library's).
    Sorted by card name."""
    found = []
    for card_id in sorted(set(old) | set(new)):
        before, after = old.get(card_id), new.get(card_id)
        if only is not None and card_id not in only:
            continue
        if not ((before and before.battlegrounds) or (after and after.battlegrounds)):
            continue
        if before is None:
            found.append(CardChange(card_id, after.name, ["new in this version"]))
        elif after is None:
            found.append(CardChange(card_id, before.name, ["gone in this version"]))
        else:
            lines = []
            for attr, word in COMPARED:
                a, b = getattr(before, attr), getattr(after, attr)
                if attr == "text":
                    a, b = plain_text(a), plain_text(b)
                if a != b:
                    if isinstance(a, list):
                        a, b = ", ".join(a) or "none", ", ".join(b) or "none"
                    lines.append(f"{word}: {a} -> {b}")
            if lines:
                found.append(CardChange(card_id, after.name, lines))
    return sorted(found, key=lambda c: (c.name.lower(), c.card_id))


def minion_types(info, library):
    """The card's races as library types, adding any type the library lacks."""
    names = list(RACE_TYPES.values()) if ALL_RACES in info.races else \
        [RACE_TYPES[r] for r in info.races if r in RACE_TYPES]
    for name in names:
        if name not in library.types:
            library.add_type(name)
    return names


def minion_from_card(info, library, name=None):
    """A library minion with the card's own name (or `name`), tier, base stats, types and
    keywords (effects are added separately), matched to its card id. Not saved."""
    if name is None:
        name = info.name + (V.GOLDEN_SUFFIX if info.golden else "")
        if name in library.minions:
            name = f"{name} ({info.card_id})"
    keywords = [ours for tag, ours in LOG_KEYWORDS.items() if tag in info.mechanics]
    minion = Minion(name=name, tier=info.tier, attack=info.attack, health=info.health,
                    types=minion_types(info, library), keywords=keywords, pool=info.pool)
    library.put_minion(minion)
    library.card_ids[info.card_id] = minion.name
    return minion


# A player card that varies by what it makes is keyed "<card id>/<made card id>".
VARIANT_SEP = "/"


def variant_info(card, made, cards):
    """CardInfo for one variant of a player card: its own id and a name with
    the made card's name added, e.g. "Rule: Some Minion"."""
    base = cards[card]
    return replace(base, card_id=f"{card}{VARIANT_SEP}{made}", name=f"{base.name}: {cards[made].name}")


def player_card_from_card(info, kind, library):
    """A library player card named after the card, with no effects yet,
    matched to its card id. Not saved."""
    name = info.name if info.name not in library.player_cards else f"{info.name} ({info.card_id})"
    card = PlayerCard(name=name, kind=kind)
    library.put_player_card(card)
    library.player_card_ids[info.card_id] = card.name
    return card
