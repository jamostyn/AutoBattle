"""Check what the real games in `inbox/` show about the tavern's shop (what is POSSIBLE).

BINDING (KNOWLEDGE.md): real games only confirm what is POSSIBLE (shop sizes
seen, tiers seen, whether a minion showed more copies than the claimed pool
allows). They say nothing about probabilities; this tool never prints one.

For every shop the log shows at the start of a refresh it counts: the minions
offered by your tavern tier, the tiers and types of those minions (from the
private card file), and for each card the copies visible to you at that moment
(in the shop, your board and hand; golden = 3). The claimed pool (copies by
tier) is read from the private data file, never from `autobattle/`.

Run (from the project folder):  python3 -m tools.shop_check [--inbox FOLDER]
A dev tool (tools/): the app never imports it.
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from autobattle.card_file import load_cards
from autobattle.game_log import DUOS_GAME_TYPES
from autobattle.game_story import StoryReader
from autobattle.tavern import load_rules
from tools.workspace_logs import INBOX_DIR, files_in


class ShopReader(StoryReader):
    """A StoryReader that also notes, at each new shop, the copies you can see."""

    def __init__(self):
        self.shops = []     # (duos?, your tier, [card ids], visible copies by card id, game number, turn number)
        super().__init__()

    def _note_tavern(self):
        before = len(self.turn.taverns) if self.turn is not None else 0
        added = super()._note_tavern()
        if added and len(self.turn.taverns) > before:
            held = Counter()
            for e in self.entities.values():
                tags = e["tags"]
                if (tags.get("CARDTYPE") == "MINION" and tags.get("ZONE") in ("PLAY", "HAND")):
                    held[e["card"]] += 1
            shop = [s.card_id for s in self.turn.taverns[-1]]
            self.shops.append((self.game_type in DUOS_GAME_TYPES, self._tier_now(), shop, held,
                               self.games, self.turn.number))
        return added

    def _tier_now(self):
        hero = self._hero(self.me)
        try:
            return int(hero["tags"].get("PLAYER_TECH_LEVEL", 0)) if hero else 0
        except ValueError:
            return 0


def base_id(card_id):
    return card_id[:-2] if card_id.endswith("_G") else card_id


def read_file(path):
    reader = ShopReader()
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            reader.feed(line)
    return reader


def report(paths, cards, rules):
    """Print nothing; return the facts as a dict (for a test or later reuse)."""
    sizes = defaultdict(Counter)        # (duos, tier) -> Counter of shop sizes
    shown_tiers = defaultdict(Counter)  # tavern tier -> Counter of minion tiers shown
    over = []                           # (card id, visible copies, claimed copies)
    unknown = Counter()
    max_visible = Counter()             # card tier -> most copies of one card visible at once
    games = []                          # (file name, game number, duos, shops, types seen)
    for path in paths:
        reader = read_file(path)
        by_game = defaultdict(list)
        for shop in reader.shops:
            by_game[shop[4]].append(shop)
        for number, shops in sorted(by_game.items()):
            types, duals = set(), set()
            for duos, tier, shop, held, _game, _turn in shops:
                if not shop or tier == 0:
                    continue
                sizes[(duos, tier)][len(shop)] += 1
                visible = Counter()
                for card in shop:
                    visible[base_id(card)] += 3 if card.endswith("_G") else 1
                for card, n in held.items():
                    visible[base_id(card)] += n * (3 if card.endswith("_G") else 1)
                for card in shop:
                    info = cards.get(base_id(card))
                    if info is None:
                        unknown[card] += 1
                        continue
                    shown_tiers[tier][info.tier] += 1
                    kinds = [r for r in info.races if r != "ALL"]
                    if len(kinds) == 1:
                        types.add(kinds[0])
                    elif len(kinds) > 1:
                        duals.add(tuple(kinds))
                    max_visible[info.tier] = max(max_visible[info.tier], visible[base_id(card)])
                    claimed = rules["copies"].get(str(info.tier))
                    if claimed is not None and visible[base_id(card)] > claimed:
                        over.append((base_id(card), visible[base_id(card)], claimed))
            games.append((path.name, number, shops[0][0], len(shops), sorted(types),
                          [d for d in sorted(duals) if not set(d) & types], sum(1 for d in duals if len(set(d) & types) == 1)))
    return {"sizes": sizes, "shown_tiers": shown_tiers, "over": over,
            "unknown": unknown, "games": games, "max_visible": max_visible}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    folder = Path(argv[argv.index("--inbox") + 1]) if "--inbox" in argv else INBOX_DIR
    paths = [path for path in files_in(folder) if path.suffix == ".log"]   # only inside the workspace
    if not paths:
        print(f"No .log files in {folder}")
        return 1
    result = report(paths, load_cards(), load_rules())
    print("Facts seen in real games: what is POSSIBLE, never odds.")
    for (duos, tier), counts in sorted(result["sizes"].items()):
        print(f"{'Duos' if duos else 'Solo'} tavern tier {tier}: shop sizes seen {dict(sorted(counts.items()))}")
    for tier, counts in sorted(result["shown_tiers"].items()):
        print(f"tavern tier {tier}: minion tiers shown {dict(sorted(counts.items()))}")
    print(f"copies visible above the claimed pool: {len(result['over'])}"
          + (f" e.g. {result['over'][:3]}" if result["over"] else ""))
    print(f"shop cards not in the card file: {sum(result['unknown'].values())}")
    print(f"most copies of one card visible at once, by the card's tier: {dict(sorted(result['max_visible'].items()))}")
    for name, number, duos, count, types, stray, one_type in result["games"]:
        print(f"{name} game {number} ({'Duos' if duos else 'Solo'}, {count} shops): "
              f"{len(types)} single-type kinds in shops: {', '.join(types)}; "
              f"dual-type minions with neither type among them: {len(stray)}; "
              f"dual-type kinds shown with only one of their types in the lobby: {one_type}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
