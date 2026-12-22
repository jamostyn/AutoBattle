"""The app's own on / off choices, saved in one small file in the user data folder
(``paths.state_path("settings.json")``). The one home for every such choice: add a name to
``DEFAULTS`` to add a setting. A missing, unreadable or odd file means the defaults; saving
never raises (a choice that could not be saved lasts until the app closes)."""

import json

from . import compat, copy_text, minion_cards, paths

AUTO_OPEN_OVERLAY = "auto_open_overlay"  # open the overlay when Hearthstone starts, close it when it quits
BEST_ORDER_IN_OVERLAY = "best_order_in_overlay"  # after each fight, work out its best order and show it in the overlay
MINION_SIZE = "minion_tile_size"  # the Minions page's tile size: a number in minion_cards.SIZES (default minion_cards.DEFAULT_SIZE)
TABLE_COPY_FORMAT = "table_copy_format"  # where copied tables are meant to be pasted: a key of copy_text.TABLE_FORMATS (dev only)
DEFAULTS = {AUTO_OPEN_OVERLAY: True, BEST_ORDER_IN_OVERLAY: False, MINION_SIZE: minion_cards.DEFAULT_SIZE,
            TABLE_COPY_FORMAT: copy_text.DEFAULT_TABLE_FORMAT}
CHOICES = {TABLE_COPY_FORMAT: tuple(key for key, _ in copy_text.TABLE_FORMATS)}   # settings with a fixed set of values
FILE_NAME = "settings.json"


class Settings:
    def __init__(self, path=None):
        """path: the file (None: the app's real one, found on first use; tests pass their own)."""
        self._path = path
        self.values = dict(DEFAULTS)
        self._load()

    @property
    def path(self):
        if self._path is None:
            self._path = paths.state_path(FILE_NAME)
        return self._path

    def _load(self):
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(saved, dict):
            for name, default in DEFAULTS.items():
                if type(saved.get(name)) is type(default) and saved[name] in CHOICES.get(name, (saved[name],)):
                    self.values[name] = saved[name]

    def get(self, name):
        return self.values[name]

    def set(self, name, value):
        if name not in DEFAULTS:
            raise KeyError(name)
        if value not in CHOICES.get(name, (value,)):
            raise ValueError(f"{name}: {value!r} is not one of {CHOICES[name]}")
        self.values[name] = value
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(self.path.name + ".tmp")  # whole file or the old one
            temporary.write_text(json.dumps(self.values, indent=2), encoding="utf-8")
            compat.replace_file(temporary, self.path)
        except OSError:
            pass
