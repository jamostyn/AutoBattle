"""The one way odds and average damage are written."""

import unittest

from autobattle import odds_text
from autobattle.duos import DuosStats
from autobattle.duos_odds import outcome_lines, short_line
from autobattle.live_odds import OddsBoard, OddsEntry, compact_text, format_line
from autobattle.simulate import Stats, summary_lines


class NumberTests(unittest.TestCase):
    def test_shares_have_two_decimals_and_never_round_to_none_or_all(self):
        """Catches: a rare outcome reading as impossible (or a near-certain one as certain), 0 and 100 with
        needless decimals, or a crash when no battle was counted."""
        for count, total, text in ((0, 3000, "0%"), (3000, 3000, "100%"), (0, 0, "0%"), (1, 3000, "0.03%"),
                                   (2999, 3000, "99.97%"), (1, 8, "12.50%"), (1, 3, "33.33%"), (2, 3, "66.67%"),
                                   (1, 20000, "0.01%"), (1, 50000, "<0.01%"), (49999, 50000, ">99.99%")):
            with self.subTest(count=count, total=total):
                self.assertEqual(odds_text.percent(count, total), text)

    def test_average_damage(self):
        """Catches: one decimal left over, a tiny average reading as none, dividing by no wins."""
        for total, wins, text in ((0, 0, "0"), (0, 5, "0"), (10, 2, "5.00"), (47, 9, "5.22"), (1, 1000, "<0.01")):
            with self.subTest(total=total, wins=wins):
                self.assertEqual(odds_text.damage(total, wins), text)


class SameEverywhere(unittest.TestCase):
    def test_every_place_writes_one_fight_alike(self):
        """Catches: the overlay, Duos, the replay and the Battle tab rounding the same fight differently."""
        numbers = dict(runs=3000, wins_a=1868, ties=1, wins_b=1131)
        solo, team = Stats(**numbers, damage_a=9751, damage_b=0), DuosStats(**numbers)
        texts = [compact_text([OddsEntry(1, 1, stats=solo)]), format_line(OddsEntry(1, 1, "H", stats=solo)),
                 "\n".join(summary_lines(solo, "You", "Opponent")), short_line(team), "\n".join(outcome_lines(team))]
        for text in texts:
            for share in ("62.27%", "0.03%", "37.70%"):
                self.assertIn(share, text)
        self.assertIn("avg dmg +5.22 / -0 ", texts[1])
        self.assertIn("average damage when winning: 5.22", texts[2])

    def test_saved_games_keep_two_decimals(self):
        """Catches: the game record storing coarser odds than were shown."""
        board = OddsBoard({}, {}, lambda *a: None)
        board.entries = [OddsEntry(1, 2, stats=Stats(runs=3000, wins_a=1868, ties=1, wins_b=1131))]
        board._note_shown()
        self.assertEqual(board.history[(1, 2)]["first"],
                         {"runs": 3000, "win": 62.27, "tie": 0.03, "loss": 37.7, "duos": False})


if __name__ == "__main__":
    unittest.main()
