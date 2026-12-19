"""The Game replay's Opponents and Refreshes tables, worked out without a window (made-up cards)."""

import unittest
from types import SimpleNamespace

from autobattle import opponents
from autobattle.game_story import Turn, read_stories
from tests.test_game_story import ME, RIVAL, RIVAL_OUT, story_log

CARDS = {"FAKE_9": SimpleNamespace(races=["BEAST"], dbf_id=0, name="Thorn"),
         "FAKE_POWER": SimpleNamespace(races=[], dbf_id=502, name="Fake Blast")}


class LobbyRowTests(unittest.TestCase):
    def setUp(self):
        self.turns = read_stories(line + "\n" for line in story_log())[0].turns
        self.powers = opponents.power_names(CARDS)

    def rows(self, index):
        return {row[1]: row for row in opponents.lobby_rows(self.turns, index, {}, CARDS, self.powers)}

    def test_each_player_with_the_board_last_seen_and_its_types(self):
        """Catches: a board shown for a player you never fought, the board of the wrong turn, types not
        from the card file, hero power not named, or the columns out of the headings' order."""
        rows = self.rows(1)
        self.assertEqual(len(next(iter(rows.values()))), len(opponents.LOBBY_HEADINGS))
        rival = rows[f"Player {RIVAL} (fought now)"]
        self.assertEqual(rival[:4], ["1", f"Player {RIVAL} (fought now)", "Rival Fake", "Fake Blast"])
        self.assertEqual(rival[4:8], ["30", "5", "3", "1"])
        self.assertEqual(rival[8:], ["turn 2: Thorn 2/2", "Beast 1"])
        self.assertEqual(rows["You"][8:], ["(your own)", ""])
        self.assertEqual(rows[f"Player {RIVAL_OUT}"][8], "not fought yet")

    def test_a_player_with_no_health_left_shows_when_they_went_out(self):
        """Catches: a knocked-out player shown with a health number, or the wrong turn named."""
        self.assertEqual(self.rows(0)[f"Player {RIVAL_OUT}"][4], "5")
        self.assertEqual(self.rows(1)[f"Player {RIVAL_OUT}"][4], "out after turn 1")
        self.assertEqual(opponents.out_after(self.turns, ME), 0)

    def test_refresh_rows_and_why_a_table_is_empty(self):
        """Catches: gold of one refresh on another, a refresh without logged gold dropped, or an old
        record's empty lobby left unexplained."""
        self.assertEqual(opponents.refresh_rows(self.turns[0]), [["1", "5", "1"], ["2", "2", "2"]])
        old = Turn(3, refreshes=2, refresh_log=[[None, 4]], combat_number=5)
        self.assertEqual(opponents.refresh_rows(old), [["1", "not in log", "4"], ["2", "not in log", "not in log"]])
        self.assertIn("Save game records", opponents.lobby_note(old))
        self.assertIn("No fight", opponents.lobby_note(Turn(4)))
        self.assertIn("turn 1", opponents.lobby_note(self.turns[0]))


class TableRoomTests(unittest.TestCase):
    def test_every_replay_table_fills_its_room(self):
        """Catches: a table narrower than its scroll area's room, whose area would ask less once shown than
        it was given when built (the main window's smallest size changing while pages are opened)."""
        from autobattle.gui import replay_tab as rt   # constants only: no window is made
        self.assertTrue(rt.table_room_is_full(opponents.LOBBY_HEADINGS, rt.LOBBY_WIDTHS))
        self.assertTrue(rt.table_room_is_full(opponents.REFRESH_HEADINGS, rt.REFRESH_WIDTHS))
        self.assertGreaterEqual(rt.TABLE_ROWS * 15, rt.TABLE_ROOM[1])   # rows of 15 px or more, plus the headings


if __name__ == "__main__":
    unittest.main()
