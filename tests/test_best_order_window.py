"""The "Best order" window with a made-up search (hidden window; skips where Tk can't start): what it shows while
the search runs, when it ends, is stopped or fails, and the button that opens it."""

import tempfile
import threading
import unittest
from pathlib import Path

from autobattle.best_order import Fight
from autobattle.game_story import read_stories
from autobattle.gui.art_loader import ArtLoader
from autobattle.gui.best_order_window import BestOrderWindow
from autobattle.gui.replay_tab import ReplayTab
from autobattle.models import DataError, Slot, Warband
from autobattle.order_search import Row, Tally, View
from autobattle.replay_fight import FightSetup
from tests.helpers import FakePrompts, find_button, hidden_root, mk, wait_until
from tests.test_game_story import story_log

LONG = "A Minion With Quite A Long Name"
MINIONS = [mk(f"{LONG} {i}", 100 + i, 200 + i) for i in range(7)]
PLAYED = tuple(range(7))


def made_up_view(finished=True):
    rows = [Row((6, *(p for p in PLAYED if p != 6)) if i == 0 else (*PLAYED[i:], *PLAYED[:i]) if i < 7
                else (*reversed(PLAYED[:i - 4]), *PLAYED[i - 4:]), Tally(wins=2000 - i, ties=300, losses=700 + i, dealt=20000, taken=9000,
                squares=300000), 1 if i < 6 else 7) for i in range(10)]
    return View(80000 if finished else 30000, 80000, 5040, rows, Row(PLAYED, Tally(wins=1500, losses=1500)),
                choosing=not finished, fresh=finished, finished=finished, played_rank=1234, others_as_good=120)


class FakeSearch:
    """Stands in for best_order.Search: shows an early list, then waits for `go`."""
    problem = None

    def __init__(self, path, key):
        self.asked = (path, key)
        board = Warband("you", 1, [Slot(m.name) for m in MINIONS])
        self.fight, self.view, self.seconds = None, View(0, 0, 0), 12.0
        self.ready = Fight(FightSetup({m.name: m for m in MINIONS}, board, board,
                                      card_ids={m.name: f"FAKE_{i}" for i, m in enumerate(MINIONS)}),
                           duos=True, label="Game 1, turn 9", rough=["A Card (missing)"] * 9)
        self.stopped = self.finished = False
        self.go = threading.Event()

    def stop(self):
        self.stopped = True
        self.go.set()

    def run(self):
        if self.problem:
            raise DataError(self.problem)
        self.fight, self.view = self.ready, made_up_view(finished=False)
        self.go.wait(20)
        if not self.stopped:
            self.view, self.finished = made_up_view(), True


class BrokenSearch(FakeSearch):
    problem = "You had no minions in this fight."


def drawn(canvas):
    return [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text"]


class BestOrderWindowTests(unittest.TestCase):
    def setUp(self):
        self.root = hidden_root()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.prompts, self.closed = FakePrompts(), []

    def make(self, search=FakeSearch):
        window = BestOrderWindow(self.root, self.prompts, "file", (1, 9), lambda: self.closed.append(1), search=search,
                                 art=ArtLoader(self.folder, fetch=lambda url: b"", threaded=False))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())
        return window

    def test_early_list_then_the_answer(self):
        """Catches: nothing shown until the end, the first look not marked as one, the played order missing,
        minions drawn in the order played on every row, the missing effect not named."""
        window = self.make()
        self.assertTrue(wait_until(self.root, lambda: drawn(window.list)))
        self.assertIn("First look", window.verdict.get())
        self.assertIn("A Card (missing)", window.notes.get())
        window.search.go.set()
        self.assertTrue(wait_until(self.root, lambda: not window.running))
        self.assertIn("Done", window.progress.get())
        self.assertIn("first 6 can't be told apart", window.verdict.get())
        texts = drawn(window.list)
        self.assertEqual(texts.count("1-6"), 6)
        stats = [text for text in texts if "/" in text]
        self.assertEqual(stats[:7], ["106/206", *[f"{100 + i}/{200 + i}" for i in range(6)]])
        self.assertIn("from 7th", texts)
        self.assertTrue(any("about 1,234th of 5,040" in text for text in drawn(window.top)))
        self.assertTrue(window.stop_button.instate(["disabled"]))

    def test_stop_and_close(self):
        """Catches: Stop that doesn't reach the search, a closed window whose search goes on."""
        window = self.make()
        self.assertTrue(wait_until(self.root, lambda: drawn(window.list)))
        find_button(window, "Stop").invoke()
        self.assertTrue(wait_until(self.root, lambda: not window.running))
        self.assertEqual(window.progress.get(), "Stopped.")
        self.assertIn("only a first look", window.verdict.get())
        find_button(window, "Close").invoke()
        self.assertEqual(self.closed, [1])
        other = self.make()
        search = other.search
        other.destroy()
        self.assertTrue(search.stopped)

    def test_a_fight_that_cannot_be_searched(self):
        """Catches: an error lost in the background, the window left saying it is reading."""
        window = self.make(BrokenSearch)
        self.assertTrue(wait_until(self.root, lambda: self.prompts.errors))
        self.assertIn("no minions", self.prompts.errors[0])
        self.assertIn("could not be searched", window.progress.get())


class ButtonTests(unittest.TestCase):
    def test_the_button_asks_about_the_chosen_turn_and_opens_one_window(self):
        """Catches: the wrong fight handed over, a second search started on top of the first."""
        root = hidden_root()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        log = Path(folder.name) / "Logs" / "Session" / "Power.log"
        log.parent.mkdir(parents=True)
        log.write_text("")
        stories, prompts, made = read_stories(story_log()), FakePrompts(), []
        from autobattle.gui import best_order_window
        self.addCleanup(best_order_window._open.clear)

        class Opened:
            def winfo_exists(self):
                return True

            def lift(self):
                pass

        def beside(parent, title, make_content):
            made.append(make_content(None, None))
            return Opened()
        tab = ReplayTab(root, prompts, logs=lambda: [log], read=lambda path: (stories, None), names=dict,
                        archive=Path(folder.name), beside=beside, orderer=lambda window, prompts, path, key, close: key)
        self.addCleanup(tab.destroy)
        button = find_button(tab, "Best order")
        button.invoke()
        tab.read_chosen(background=False)
        button.invoke()
        self.assertEqual(prompts.errors, ["Read a game log first.", "Pick a turn first."])
        turn = next(i for i, turn in enumerate(stories[0].turns) if turn.combat_number)
        tab.tree.selection_set(f"g0t{turn}")
        button.invoke()
        self.assertEqual(made, [(stories[0].number, stories[0].turns[turn].combat_number)])
        button.invoke()
        self.assertEqual(len(made), 1)
        self.assertIn("already open", prompts.errors[-1])


if __name__ == "__main__":
    unittest.main()
