"""Card pictures by game card id: where each comes from, where it is kept, and
fetching one. Real pictures are game art, so they are kept only in the
private data/card_art/ folder (git-ignored), fetched when the program runs.

No window and no thread here: `fetch_art` waits for the network, so a window
calls it from its own worker (gui/art_loader.py).

Source: HearthstoneJSON's art site (same people as the card file). Pictures
are PNG, which tkinter shows without extra packages (checked 2026-12-10:
`content-type: image/png`, about 150 KB a card).
"""

import json
import re
import urllib.request
from pathlib import Path

from .compat import tls_context
from .models import DataError
from .card_data_files import GOLDEN
from .paths import CARD_DATA_DIR, card_data_file

ART_DIR = CARD_DATA_DIR / "card_art"
CARD = "card"  # the one kind drawn (the overlay's whole-card cells)
SOURCES = {
    CARD: "https://art.hearthstonejson.com/v1/bgs/latest/enUS/256x/{card}.png",  # the whole card, 256 wide
}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
GOLDEN_SUFFIX = "_G"
# Every id in the card file matches this (36,802 of 36,802, 2026-12-10). It
# also keeps an id read from the log from naming a path outside the folder.
CARD_ID = re.compile(r"[A-Za-z0-9_]+")
MAX_BYTES = 2 << 20      # pictures are 20-150 KB; anything far bigger is not one
FETCH_TIMEOUT_S = 15     # a slow network should fail a picture, not hold the queue for minutes


def art_path(card_id, kind, folder=ART_DIR):
    if kind not in SOURCES:
        raise DataError(f"Unknown kind of card picture: {kind}")
    if not CARD_ID.fullmatch(card_id or ""):
        raise DataError(f"Not a card id: {card_id!r}")
    # The art site has no golden pictures (checked 2026-12-10: BG29_300_G and
    # BG_TTN_401_G give 404, their normal cards give PNGs): a golden id uses
    # its normal card's file. Every function here goes through this one place.
    if card_id.endswith(GOLDEN_SUFFIX):
        card_id = card_id[:-len(GOLDEN_SUFFIX)]
    else:  # older golden ids (TB_BaconUps_093, BG31_171_Gt): the saved list
        card_id = golden_to_normal(folder).get(card_id, card_id)
    return Path(folder) / kind / f"{card_id}.png"


GOLDEN_MAP = "golden_to_normal.json"  # in the art folder; written by tools/fetch_all_art.py
_maps = {}


def _golden_map_file(folder):
    """Beside the pictures, except that the app's own folder uses the synced list when there is one."""
    return card_data_file(GOLDEN.place) if folder == ART_DIR else folder / GOLDEN_MAP


def golden_to_normal(folder=ART_DIR):
    """Golden card id -> its normal card's id, for golden ids not ending in _G
    (read once per folder; empty, and looked for again next time, while the list is missing:
    the card data may be imported while the app runs)."""
    folder = Path(folder)
    if folder not in _maps:
        try:
            _maps[folder] = json.loads(_golden_map_file(folder).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return _maps[folder]


def build_golden_map(cards):
    """From the card file: every golden Battlegrounds minion whose id does not
    end in _G -> its normal card. Same id with the "_G" taken out if that card
    exists (BG31_171_Gt -> BG31_171t), else the one normal minion of that name
    (first by id when several share it)."""
    normal = {}
    for cid in sorted(cards):
        c = cards[cid]
        if c.battlegrounds and c.card_type == "MINION" and not c.golden:
            normal.setdefault(c.name, cid)
    found = {}
    for cid, c in cards.items():
        if not (c.battlegrounds and c.card_type == "MINION" and c.golden) or cid.endswith(GOLDEN_SUFFIX):
            continue
        plain = cid.replace(GOLDEN_SUFFIX, "", 1)
        if plain != cid and plain in cards and not cards[plain].golden:
            found[cid] = plain
        elif c.name in normal:
            found[cid] = normal[c.name]
    return found


def cached(card_id, kind, folder=ART_DIR):
    """The saved picture's path, or None if it has not been fetched yet."""
    path = art_path(card_id, kind, folder)
    return path if path.is_file() else None


def _fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "AutoBattle card art"})
    with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_S, context=tls_context()) as response:
        return response.read(MAX_BYTES + 1)


def fetch_art(card_id, kind, folder=ART_DIR, fetch=_fetch):
    """Download one picture into the folder (if not there yet) and return its
    path. Raises DataError if it can't be had (offline, no such picture, not
    a PNG). fetch(url) -> bytes is swappable so tests never use the network."""
    path = art_path(card_id, kind, folder)
    if path.is_file():
        return path
    card_id = path.stem  # a golden id was mapped to its normal card by art_path
    url = SOURCES[kind].format(card=card_id)
    try:
        data = fetch(url)
    except (OSError, ValueError) as err:  # URLError and HTTPError are OSErrors
        raise DataError(f"Could not fetch the picture {url}: {err}") from err
    if not data.startswith(PNG_SIGNATURE) or len(data) > MAX_BYTES:
        raise DataError(f"Not a PNG picture: {url}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".part")
        temp.write_bytes(data)
        temp.replace(path)  # a half-written picture never takes the real name
    except OSError as err:
        raise DataError(f"Could not save the picture to {path}: {err}") from err
    return path
