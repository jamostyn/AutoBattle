"""Does a card-data folder really load? The trial before a published version is used, and before one is published.

Stricter than the loaders, which forgive a missing file or effect: every file must be there, every effect must
be one this app can run, and none may name a script (a program): published card data is data only.
Run as a program of its own (``--check-card-data FOLDER``), so data that stops Python or hangs can't stop the app.
"""

import json
import subprocess
import sys
from pathlib import Path

from . import compat, paths, vocabulary as V
from .card_art import CARD_ID
from .card_data_files import CARDS, EFFECTS, FILES, GOLDEN, RULES, STATUS
from .card_effects import catalog_problems, fitting_catalog, load_catalog, load_status
from .card_file import load_cards
from .catalog_minions import add_catalog_minions, catalog_cards
from .library import Library
from .models import DataError
from .tavern import load_pool_cards, load_rules

FLAG = "--check-card-data"
TIME_LIMIT_S = 180   # reading today's data takes about a second; a slow computer gets plenty
FOUND = 3            # exit code for "this data has problems" (1 is also what a crash gives)
SHOWN = 20           # problems printed at most


def _names_a_script(value):
    if isinstance(value, dict):
        return "script" in value or value.get("action") == V.CUSTOM or any(map(_names_a_script, value.values()))
    return isinstance(value, list) and any(map(_names_a_script, value))


def problems(folder):
    """What is wrong with the card data in ``folder``, as plain sentences ([] = it all loads)."""
    folder = Path(folder)
    absent = [f"{f.words} is missing" for f in FILES if not (folder / f.place).is_file()]
    if absent:
        return absent
    try:
        cards = load_cards(folder / CARDS.place)
        if not catalog_cards(cards) or not load_pool_cards(folder / CARDS.place):
            return ["the card file has no Battlegrounds minions"]
        catalog = load_catalog(folder / EFFECTS.place)
        if not catalog:
            return ["there are no card effects"]
        load_rules(folder / RULES.place)
        status = load_status(folder / STATUS.place)
        golden = json.loads((folder / GOLDEN.place).read_text(encoding="utf-8"))
        for words, table in ((STATUS.words, status), (GOLDEN.words, golden)):
            if not isinstance(table, dict) or not all(isinstance(v, str) for v in table.values()):
                return [f"{words} is not in the expected form"]
        if not all(CARD_ID.fullmatch(i) for pair in golden.items() for i in pair):   # they name picture files
            return [f"{GOLDEN.words} holds something that is not a card id"]
        scripts = [f"card {card_id} names an effect script" for card_id, entry in catalog.items()
                   if _names_a_script(entry)]
        if scripts:
            return scripts
        library = Library(folder / "not-saved.json")   # in memory only
        catalog = fitting_catalog(cards, catalog)      # an entry with older effects to go back to is no problem
        return add_catalog_minions(library, cards, catalog) + catalog_problems(library, cards, catalog)
    except (OSError, MemoryError):
        raise   # the computer's fault: nothing is known about the data
    except Exception as problem:  # whatever it is, this data can't be used
        return [f"{type(problem).__name__}: {problem}" if not isinstance(problem, DataError) else str(problem)]


def problems_apart(folder):
    """``problems``, worked out by a second copy of this program. DataError when that could not be started or
    took too long (nothing is known about the data then)."""
    try:
        done = subprocess.run(**compat.own_program(FLAG, str(folder)), capture_output=True, text=True,
                              errors="replace", timeout=TIME_LIMIT_S, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as problem:
        raise DataError(f"The new card data couldn't be checked ({problem}). The card data in use stays.") from None
    if done.returncode == 0:
        return []
    if done.returncode != FOUND:   # stopped, crashed, no memory: says nothing about the data
        raise DataError(f"The new card data couldn't be checked (code {done.returncode}). The card data in use stays.")
    return (done.stderr or "").strip().splitlines()[:SHOWN] or ["it doesn't load"]


def told_at_start(worked):
    """Called once the app has loaded its card data. When that failed, the synced version is given up only if the
    data itself is at fault, not for a passing read error or something in the user's own library."""
    if paths.SYNCED and not worked:
        try:
            if not problems(paths.SYNCED[1]):
                return
        except OSError:
            return
    paths.synced_loaded(worked)


def main(argv):
    if len(argv) != 1:
        print(f"{FLAG} FOLDER", file=sys.stderr)
        return 2
    found = problems(argv[0])
    stream = sys.stderr if found else sys.stdout
    if stream:   # None in a windowed Windows build
        print("\n".join(found[:SHOWN]) or "card data OK", file=stream)
    return FOUND if found else 0
