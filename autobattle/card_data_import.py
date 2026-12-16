"""Put the private card data on a device: copy it from a folder into the card-data folder.

Releases carry code only, so a freshly installed app has no card data. This copies the parts the
app reads (``COPIED``) from a folder that has them (the development ``data/`` folder, or a copy of
it on a stick or a shared drive) into ``paths.CARD_DATA_DIR``. Safe to repeat: a file already
there with the same size and date is skipped, nothing is ever deleted, so new cards later need
the same copy again. Two things in such a folder are never taken, and the summary says so: the
saved library (a person's own minions and warbands: copying it would replace this person's) and
effect scripts (programs the app would run; every real card effect is plain data). No window here; the menu entry is in ``gui/app.py``.

    python3 -m autobattle.card_data_import FOLDER       (or:  "Autobattler Helper" --import-card-data FOLDER)
"""

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .card_art import saved_whole
from .card_data_files import CARDS, RULES
from .models import DataError

# What is copied, as paths under the source folder. A folder is copied whole (files only, not the
# development tools some hold); "effects" copies its top-level .json files only (the catalog and
# the status file), never scripts, effects/tools/ or notes.
COPIED = (CARDS.place, "cards/builds", "effects", "card_art", RULES.place)
FLAT_FOLDERS = ("effects",)
LIBRARY = "library.json"   # the user's own: never copied, never replaced
SKIPPED_NAMES = {"__pycache__", ".DS_Store"}
MARKERS = (CARDS.place, "effects", RULES.place, "card_art")   # one must exist


@dataclass
class Summary:
    copied: int = 0
    skipped: int = 0
    bytes_copied: int = 0
    scripts_left: int = 0        # effect scripts in the folder, not taken
    library_left: bool = False   # the folder holds a saved library, not taken
    damaged: int = 0             # pictures cut short in the folder, not taken (never over a good one)

    def text(self):
        mb = self.bytes_copied / 1e6
        lines = [f"Copied {self.copied} files ({mb:.0f} MB); {self.skipped} were already there "
                 "and up to date."]
        if self.library_left:
            lines.append(f"The folder also holds saved minions and warbands ({LIBRARY}). They were not "
                         "copied, so your own stay as they are.")
        if self.scripts_left:
            lines.append(f"{self.scripts_left} effect script{'s were' if self.scripts_left != 1 else ' was'} "
                         "not copied: scripts are programs, and the card effects don't need any.")
        if self.damaged:
            many = self.damaged != 1
            lines.append(f"{self.damaged} picture{'s' if many else ''} in that folder {'are' if many else 'is'} "
                         f"damaged (cut short when downloaded) and {'were' if many else 'was'} not copied. "
                         "The app downloads them itself when it shows them.")
        if paths.SYNCED:
            lines.append(f"This app uses synced card data (version {paths.SYNCED[0]}), so of this folder only the "
                         "pictures and the card files of other game versions are used.")
        return "\n\n".join(lines)


def find_source(chosen):
    """The folder that holds the card data: ``chosen`` itself, or its ``data`` folder."""
    chosen = Path(chosen)
    for folder in (chosen, chosen / "data"):
        if any((folder / marker).exists() for marker in MARKERS):
            return folder
    raise DataError(f"{chosen} doesn't look like card data: it has no cards/cards.json, effects, "
                    "tavern_rules.json or card_art.")


def _same(source, target):
    try:
        a, b = source.stat(), target.stat()
    except OSError:
        return False
    return a.st_size == b.st_size and int(a.st_mtime) == int(b.st_mtime)


def _files(source):
    """Every (file, name under the source) to copy."""
    for name in COPIED:
        path = source / name
        if path.is_file():
            yield path, name
        elif path.is_dir():
            found = ([i for i in path.glob("*") if i.suffix == ".json"]
                     if name in FLAT_FOLDERS else path.rglob("*"))
            for item in sorted(found):
                if item.is_file() and not SKIPPED_NAMES & set(item.relative_to(source).parts):
                    yield item, item.relative_to(source).as_posix()


def import_card_data(chosen, dest=None, progress=None):
    """Copy the card data from ``chosen`` into ``dest`` (default: the card-data folder).
    ``progress(done)`` is called now and then with the number of files looked at.
    -> Summary. DataError for a folder with no card data, or the same folder."""
    source = find_source(chosen)
    dest = Path(dest or paths.CARD_DATA_DIR)
    if source.resolve() == dest.resolve():
        raise DataError("That is the folder the app already uses; pick the folder to copy from.")
    summary = Summary(scripts_left=len(list((source / "effects").glob("*.py"))),
                      library_left=(source / LIBRARY).is_file())
    for number, (item, name) in enumerate(_files(source), 1):
        target = dest / name
        if item.suffix == ".png" and not saved_whole(item):
            summary.damaged += 1
        elif _same(item, target):
            summary.skipped += 1
        else:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)
            except OSError as err:
                raise DataError(f"Could not copy {name}: {err}") from err
            summary.copied += 1
            summary.bytes_copied += item.stat().st_size
        if progress and number % 50 == 0:
            progress(number)
    return summary


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        print(import_card_data(argv[0], progress=lambda n: print(f"  {n} files looked at...")).text())
    except DataError as err:
        print(err, file=sys.stderr)
        return 1
    print(paths.missing_text() or f"Card data is in place: {paths.CARD_DATA_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
