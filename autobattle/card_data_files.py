"""The card data's files: the ONE list of what a card-data version holds and where the app keeps each.

``paths`` (what is missing), the version check and the publishing script read it. A name that is not
here is never accepted from outside, so nothing can be put anywhere else and no program can come along.
"""

from dataclasses import dataclass

MB = 1 << 20


@dataclass(frozen=True)
class CardFile:
    name: str            # its name in a published version; ".gz" = packed, unpacked when it is stored
    place: str           # where it sits under a card-data folder
    words: str           # what it holds, for messages
    largest: int         # bytes once unpacked; several times today's size, refuses a runaway file
    needed: bool = True  # the app says so when it is missing (a published version always has every file)

    @property
    def packed(self):
        return self.name.endswith(".gz")


CARDS = CardFile("cards.json.gz", "cards/cards.json", "the card file", 60 * MB)                 # 10 MB today
EFFECTS = CardFile("card_effects.json", "effects/card_effects.json", "the card effects", 5 * MB)  # 65 KB
STATUS = CardFile("status.json", "effects/status.json", "the list of rough effects", MB, needed=False)
RULES = CardFile("tavern_rules.json", "tavern_rules.json", "the shop rules", MB)
GOLDEN = CardFile("golden_to_normal.json", "card_art/golden_to_normal.json", "the golden pictures list", MB,
                  needed=False)
FILES = (CARDS, EFFECTS, STATUS, RULES, GOLDEN)
BY_NAME = {f.name: f for f in FILES}
