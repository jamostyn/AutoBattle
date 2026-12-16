"""The saved collection of minion types, minions and warbands (one JSON file)."""

import hashlib
import itertools
import json
import os
from pathlib import Path

from . import compat, vocabulary as V
from .paths import CARD_DATA_DIR
from .models import (DataError, Minion, PlayerCard, Warband, effect_parts, validate_minion, validate_player_card,
                     validate_warband)

# Saved next to the code so the same folder works on Windows and Mac.
DEFAULT_PATH = CARD_DATA_DIR / "library.json"


class Library:
    def __init__(self, path):
        self.path = Path(path)
        self.types = list(V.DEFAULT_TYPES)
        self.minions = {}   # name -> Minion
        # Names of the minions that come from the card file (catalog_minions.py): in `minions` so
        # warbands and battles use them, but read-only and never saved.
        self.catalog = set()
        self.catalog_golden = set()   # the golden ones among them (the Minions list hides these by default)
        self.catalog_copies = set()   # older sets' copies of a Battlegrounds card (hidden by default too)
        self.warbands = {}    # name -> Warband
        # Custom effect files (custom.load_scripts). Loaded by the window, not saved here.
        self.scripts = {}
        # Game card id -> library minion name, for importing boards from game logs.
        self.card_ids = {}
        self.player_cards = {}     # name -> PlayerCard (hero powers, trinkets, ...)
        self.player_card_ids = {}  # game card id -> player card name
        self._known = None    # checksum of the file as this copy last read or wrote it (None: there was none)
        self._aside = None    # where this copy saves once someone else has changed the file
        self.on_aside = lambda path: None   # called after each save that went there (the window tells the user)

    # --- File ---------------------------------------------------------------
    @classmethod
    def load(cls, path=DEFAULT_PATH):
        """Read the library file; a missing file gives a fresh empty library."""
        library = cls(path)
        if not library.path.exists():
            return library
        try:
            data = library.path.read_bytes()
            raw = json.loads(data.decode("utf-8"))
            library.types = list(raw["types"])
            library.minions = {m["name"]: Minion.from_dict(m) for m in raw["minions"]}
            library.warbands = {b["name"]: Warband.from_dict(b) for b in raw["warbands"]}
            library.card_ids = dict(raw.get("card_ids", {}))  # older files have none
            library.player_cards = {c["name"]: PlayerCard.from_dict(c)
                                    for c in raw.get("player_cards", [])}
            library.player_card_ids = dict(raw.get("player_card_ids", {}))
            library._known = hashlib.sha256(data).digest()
        except (OSError, ValueError, KeyError, TypeError) as err:
            raise DataError(
                f"Could not read the library file {library.path}: {err}. "
                "Fix or move the file, then start again."
            ) from err
        return library

    def save(self):
        """Write the whole library, in one step (a crash or full disk leaves the old file). If the file isn't the
        one this copy last read or wrote, another copy of the program (or a person) changed it: it is left as it
        is, and this copy's version is saved whole beside it (``on_aside`` says where): that counts as saved.
        DataError when nothing could be written."""
        raw = {
            "types": self.types,
            "minions": [m.to_dict() for m in self.minions.values() if m.name not in self.catalog],
            "warbands": [b.to_dict() for b in self.warbands.values()],
            "card_ids": {card: name for card, name in self.card_ids.items() if name not in self.catalog},
            "player_cards": [c.to_dict() for c in self.player_cards.values()],
            "player_card_ids": self.player_card_ids,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = json.dumps(raw, indent=2).encode("utf-8")
            if self._aside is None and not self._changed_by_others(data):
                self._write(self.path, data)
                self._known = hashlib.sha256(data).digest()
                return
            self._write_aside(data)
        except OSError as err:
            raise DataError(f"Could not save the library to {self.path}: {err}") from err
        self.on_aside(self._aside)

    def _changed_by_others(self, data):
        """Whether the file now holds something this copy has neither read nor written (nor is about to write)."""
        try:
            found = hashlib.sha256(self.path.read_bytes()).digest()
        except FileNotFoundError:
            return False   # gone: there is nothing to write over
        return found not in (self._known, hashlib.sha256(data).digest())

    def _write_aside(self, data):
        if self._aside is not None:
            return self._write(self._aside, data)
        for number in itertools.count(1):
            path = self.path.with_name(f"{self.path.stem} (other copy {number}).json")
            try:
                open(path, "xb").close()   # takes the name: two copies never choose the same one
                break
            except FileExistsError:
                pass
        try:
            self._write(path, data)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        self._aside = path

    @staticmethod
    def _write(path, data):
        temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")   # its own name: two copies never share one
        try:
            with open(temp, "wb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            compat.replace_file(temp, path)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise

    # --- Minions ------------------------------------------------------------
    def put_minion(self, minion, old_name=None):
        """Add a minion, or replace the one called old_name (renames follow
        through to every warband and summon effect that used the old name)."""
        validate_minion(minion, self.types)
        self.refuse_catalog(minion.name, old_name)
        if minion.name != old_name and minion.name in self.minions:
            raise DataError(f"A minion called {minion.name!r} already exists.")
        for effect in effect_parts(minion.effects):
            target = effect.get("minion")
            if target and target not in self.minions and target not in (minion.name, old_name):
                raise DataError(f"Effect summons {target!r}, which is not in the library.")
        if old_name is not None and old_name != minion.name:
            self._rename_minion_references(old_name, minion.name, minion)
            # Rebuild the dict so the renamed minion keeps its place in lists.
            self.minions = {
                (minion.name if name == old_name else name): m
                for name, m in self.minions.items()
            }
        self.minions[minion.name] = minion

    def refuse_catalog(self, *names):
        for name in names:
            if name in self.catalog:
                raise DataError(f"{name!r} is a card catalog minion and can't be changed. "
                                "Use Copy to make one you can edit.")

    def _rename_minion_references(self, old, new, renamed):
        for card_id, name in self.card_ids.items():
            if name == old:
                self.card_ids[card_id] = new
        for warband in self.warbands.values():
            for slot in warband.every_slot():
                if slot.minion == old:
                    slot.minion = new
        for other in [*self.minions.values(), renamed, *self.player_cards.values()]:
            for effect in effect_parts(other.effects):
                if effect.get("minion") == old:
                    effect["minion"] = new

    def minion_users(self, name):
        """Plain descriptions of everything that still needs this minion."""
        users = [f"warband {b.name!r}" for b in self.warbands.values()
                 if any(slot.minion == name for slot in b.every_slot())]
        users += [f"minion {m.name!r} (summons it)" for m in self.minions.values()
                  if m.name != name and any(e.get("minion") == name for e in effect_parts(m.effects))]
        users += [f"player card {c.name!r} (summons it)" for c in self.player_cards.values()
                  if any(e.get("minion") == name for e in effect_parts(c.effects))]
        return users

    def delete_minion(self, name):
        self.refuse_catalog(name)
        users = self.minion_users(name)
        if users:
            raise DataError(f"Cannot delete {name!r}; still used by: " + ", ".join(users) + ".")
        # Game cards matched to it are forgotten; the next import asks again.
        self.card_ids = {card: minion for card, minion in self.card_ids.items() if minion != name}
        del self.minions[name]

    # --- Warbands -------------------------------------------------------------
    def put_warband(self, warband, old_name=None):
        validate_warband(warband)
        if warband.name != old_name and warband.name in self.warbands:
            raise DataError(f"A warband called {warband.name!r} already exists.")
        for slot in warband.every_slot():
            if slot.minion not in self.minions:
                raise DataError(f"Warband uses {slot.minion!r}, which is not in the library.")
        for entry in self._card_entries(warband):
            linked = entry.get("player_card")
            if linked is not None and linked not in self.player_cards:
                raise DataError(f"Warband uses player card {linked!r}, which is not in the library.")
        if old_name is not None and old_name != warband.name:
            del self.warbands[old_name]
        self.warbands[warband.name] = warband

    def delete_warband(self, name):
        del self.warbands[name]

    # --- Player cards ---------------------------------------------------------
    def put_player_card(self, card, old_name=None):
        """Add a player card, or replace the one called old_name (renames
        follow into warbands and game card ids)."""
        validate_player_card(card)
        if card.name != old_name and card.name in self.player_cards:
            raise DataError(f"A player card called {card.name!r} already exists.")
        for effect in effect_parts(card.effects):
            if effect.get("minion") and effect["minion"] not in self.minions:
                raise DataError(f"Effect summons {effect['minion']!r}, which is not in the library.")
        if old_name is not None and old_name != card.name:
            for warband in self.warbands.values():
                for entry in self._card_entries(warband):
                    if entry.get("player_card") == old_name:
                        entry["player_card"] = card.name
            for card_id, name in self.player_card_ids.items():
                if name == old_name:
                    self.player_card_ids[card_id] = card.name
            self.player_cards = {(card.name if n == old_name else n): c
                                 for n, c in self.player_cards.items()}
        self.player_cards[card.name] = card

    @staticmethod
    def _card_entries(warband):
        """Every entry in a warband that may link to a player card: its
        extras and the cards attached to its minions."""
        return [*warband.extras, *(e for slot in warband.every_slot() for e in slot.attached or [])]

    def player_card_users(self, name):
        return [f"warband {b.name!r}" for b in self.warbands.values()
                if any(e.get("player_card") == name for e in self._card_entries(b))]

    def delete_player_card(self, name):
        users = self.player_card_users(name)
        if users:
            raise DataError(f"Cannot delete {name!r}; still used by: " + ", ".join(users) + ".")
        self.player_card_ids = {c: n for c, n in self.player_card_ids.items() if n != name}
        del self.player_cards[name]

    # --- Minion types -------------------------------------------------------
    def add_type(self, name):
        name = name.strip()
        if not name:
            raise DataError("A type needs a name.")
        if name in self.types:
            raise DataError(f"Type {name!r} already exists.")
        self.types.append(name)

    def remove_type(self, name):
        users = [m.name for m in self.minions.values() if name in m.types]
        users += [m.name for m in [*self.minions.values(), *self.player_cards.values()]
                  if any(name in (e.get("type"), e.get("event_type")) for e in m.effects)
                  and m.name not in users]
        if users:
            raise DataError(f"Cannot remove type {name!r}; used by: " + ", ".join(users) + ".")
        self.types.remove(name)
