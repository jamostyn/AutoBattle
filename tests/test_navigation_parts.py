"""The Back / Forward wiring (gui/navigation.py) built from stand-in widgets: no window, so it runs everywhere.
It builds the tabs' parts through the same function the app uses and gives them to a Navigator, so a call
that does not match its definition fails here and not only when the real window is built."""

import unittest
from pathlib import Path
from unittest import mock

from autobattle.gui import navigation


class Widget:
    """Anything with the few calls the navigation makes. Keeps its bindings and a picked item."""

    def __init__(self, name="w", items=()):
        self.name, self.items, self.picked, self.bound = name, set(items), [], {}
        self.kids = []

    def __str__(self):
        return self.name

    def bind(self, sequence, function, add=None):
        self.bound.setdefault(sequence, []).append(function)

    def pack(self, **options):
        pass

    def state(self, flags):
        self.flags = flags

    def after(self, ms, function):
        return "job"

    def after_idle(self, function):
        function()

    def after_cancel(self, job):
        pass

    # table / list / tree
    def selection(self):
        return tuple(self.picked)

    def selection_set(self, items=()):
        self.picked = [items] if isinstance(items, str) else list(items)

    def see(self, item):
        pass

    def exists(self, item):
        return item in self.items

    # notebook
    def tabs(self):
        return [str(k) for k in self.kids]

    def select(self, tab=None):
        if tab is not None:
            self.current = str(tab)
        return getattr(self, "current", self.name)

    def index(self, page):
        return 0

    # listbox
    def curselection(self):
        return (0,) if self.picked else ()

    def get(self, index):
        return self.picked[0]


class Tab:
    """A tab stand-in: its name is its path in the notebook; the keyword arguments are its parts."""

    def __init__(self, name, **parts):
        self.name = name
        self.__dict__.update(parts)

    def __str__(self):
        return self.name


def tabs():
    minions = Tab("minions", table=Widget("minions-table", ["x"]))
    players = Tab("players", table=Widget("players-table", ["x"]))
    warbands = Tab("warbands", names=Widget("names"), current_name=None,
                   library=Tab("library", warbands={}), refresh=lambda: None)
    tavern = Tab("tavern", pages=Widget("pages"), odds_panel=Tab("odds-panel", table=Widget("odds")))
    replay = Tab("replay", tree=Widget("tree"), read_path=None, read_log=lambda *a, **k: None, after_read=None)
    return minions, players, warbands, tavern, replay


class NavigationPartsTest(unittest.TestCase):
    def test_the_apps_parts_build_and_a_navigator_takes_them(self):
        # Catches: a Spot built with an argument it does not take (the first window build failed on it).
        minions, players, warbands, tavern, replay = tabs()
        spots = navigation.main_spots(minions, players, warbands, tavern, replay)
        self.assertEqual(len(spots), 5)
        notebook = Widget("notebook")
        notebook.kids = [minions, players, warbands, tavern, replay]
        notebook.select("minions")
        root = Widget("root")
        with mock.patch.object(navigation.ttk, "Frame", lambda *a, **k: Widget("bar")), \
                mock.patch.object(navigation.ttk, "Button", lambda *a, **k: Widget("button")):
            navigator = navigation.Navigator(root, notebook, spots)
        self.assertTrue(root.bound)                       # both shortcuts bound
        self.assertIn("<<NotebookTabChanged>>", tavern.pages.bound)   # the Tavern page change is watched
        self.assertIn("<ButtonRelease-1>", minions.table.bound)
        self.assertTrue(callable(replay.after_read))      # a read the person makes is noticed
        self.assertEqual(navigator.history.places, [("minions", None)])
        replay.after_read()                               # and noted without a failure
        for spot in navigator.spots.values():             # every part answers every question
            detail = spot.get()
            self.assertTrue(spot.exists(detail))
            spot.show(detail, lambda: None)
        notebook.select("warbands")
        navigator.note()
        navigator.back()
        self.assertEqual(notebook.select(), "minions")
        navigator.forward()
        self.assertEqual(notebook.select(), "warbands")
        self.assertEqual(len(navigator.history.places), 2)   # moving added no step

    def test_a_spot_takes_every_part_the_navigator_asks_of_it(self):
        spot = navigation.Spot()
        self.assertEqual((spot.watch, spot.pages, spot.connect), ((), (), None))


if __name__ == "__main__":
    unittest.main()
