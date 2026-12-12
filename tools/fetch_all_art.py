"""Save every Battlegrounds minion's card picture ahead of time, so the app
never has to download one while you play.

Takes the card file (data/cards/cards.json), picks every non-golden card with
`battlegrounds` true and type MINION, and saves its whole-card picture into
data/card_art/card/ (card_art.fetch_art). Pictures already saved are skipped,
so it can be stopped and run again. A few downloads at a time, with a short
pause (art.hearthstonejson.com is a free service: be polite). Golden minions
need nothing: they use the normal card's picture (card_art.art_path).

Run (from the project folder):  python3 -m tools.fetch_all_art [--workers N] [--pause S]
Count only (no network, nothing saved): python3 -m tools.fetch_all_art --check [--folder CARD_DATA_FOLDER]
  every Battlegrounds minion, golden ones too, looked up the way the app looks (card_art.cached).
"""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from autobattle import card_art
from autobattle.card_file import load_cards
from autobattle.models import DataError
from autobattle.paths import CARD_DATA_DIR

WORKERS = 3
PAUSE_S = 0.2   # each worker waits this long after every download


def minion_ids(cards):
    return sorted(i for i, c in cards.items()
                  if c.battlegrounds and c.card_type == "MINION" and not c.golden
                  and not i.endswith(card_art.GOLDEN_SUFFIX))


def coverage(cards, folder=card_art.ART_DIR):
    """-> (found, missing ids): every Battlegrounds minion (golden too) looked up as the app does."""
    ids = sorted(i for i, c in cards.items() if c.battlegrounds and c.card_type == "MINION")
    missing = [i for i in ids if card_art.cached(i, card_art.CARD, folder) is None]
    return len(ids) - len(missing), missing


def fetch_all(ids, workers=WORKERS, pause=PAUSE_S, folder=card_art.ART_DIR, fetch=card_art._fetch):
    """-> (saved, already_there, missing: {id: reason})."""
    todo = [i for i in ids if card_art.cached(i, card_art.CARD, folder) is None]

    def one(card_id):
        try:
            card_art.fetch_art(card_id, card_art.CARD, folder, fetch)
            result = None
        except DataError as err:
            result = str(err)
        time.sleep(pause)
        return card_id, result
    saved, missing = 0, {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for n, (card_id, error) in enumerate(pool.map(one, todo), 1):
            if error:
                missing[card_id] = error
            else:
                saved += 1
            if n % 100 == 0:
                print(f"  {n} of {len(todo)} done", flush=True)
    return saved, len(ids) - len(todo), missing


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--workers", type=int, default=WORKERS)
    parser.add_argument("--pause", type=float, default=PAUSE_S)
    parser.add_argument("--check", action="store_true", help="only count the pictures the app finds")
    parser.add_argument("--folder", help="with --check: a card-data folder (default: the app's own)")
    args = parser.parse_args()
    if args.check:
        base = Path(args.folder) if args.folder else CARD_DATA_DIR
        found, missing = coverage(load_cards(base / "cards" / "cards.json"), base / "card_art")
        print(f"{found} of {found + len(missing)} Battlegrounds minions have a picture the app finds; "
              f"{len(missing)} do not")
        for card_id in missing[:20]:
            print(f"  {card_id}")
        return
    cards = load_cards()
    golden = card_art.build_golden_map(cards)
    (card_art.ART_DIR / card_art.GOLDEN_MAP).write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")
    print(f"{len(golden)} older golden ids mapped to their normal card's picture")
    ids = minion_ids(cards)
    print(f"{len(ids)} Battlegrounds minions (non-golden) in the card file")
    saved, there, missing = fetch_all(ids, args.workers, args.pause)
    print(f"saved {saved}, already there {there}, not on the site {len(missing)}")
    for card_id in sorted(missing)[:10]:
        print(f"  {card_id}: {missing[card_id]}")


if __name__ == "__main__":
    main()
