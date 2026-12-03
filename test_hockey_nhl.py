import unittest
from datetime import datetime, timezone

from hockey_nhl import observe_period_strategies, scoreboard_dates


NOW = datetime(2026, 12, 3, 3, tzinfo=timezone.utc)


def goal(team, period):
    return {"teamAbbrev": team, "periodDescriptor": {"number": period, "periodType": "REG"}}


def game(period, home=0, away=0, goals=None, status="LIVE"):
    return {
        "id": 2026020447, "gameDate": "2026-12-02", "gameState": status,
        "periodDescriptor": {"number": period, "periodType": "REG"},
        "clock": {"inIntermission": False, "secondsRemaining": 1175},
        "homeTeam": {"abbrev": "UTA", "score": home},
        "awayTeam": {"abbrev": "WPG", "score": away},
        "goals": [] if goals is None else goals,
    }


class NHLPeriodTest(unittest.TestCase):
    def test_h4_deduplicates_and_settles_without_touching_alerts(self):
        state = {}
        self.assertEqual(observe_period_strategies(state, [game(2), game(2)], NOW)["new"]["hockey4"], 1)
        self.assertEqual(observe_period_strategies(state, [game(2)], NOW)["new"]["hockey4"], 0)
        final = game(3, home=1, goals=[goal("UTA", 2)], status="OFF")
        self.assertEqual(observe_period_strategies(state, [final], NOW)["hockey4"]["wins"], 1)
        self.assertNotIn("alerts", state)

    def test_h5_accepts_tied_nonzero_score_and_detects_a_goalless_third(self):
        state = {}
        goals = [goal("UTA", 1), goal("WPG", 2)]
        row = game(3, 1, 1, goals)
        self.assertEqual(observe_period_strategies(state, [row], NOW)["new"]["hockey5"], 1)
        shootout = game(3, 2, 1, goals, "OFF")
        shootout["periodDescriptor"] = {"number": 5, "periodType": "SO"}
        self.assertEqual(observe_period_strategies(state, [shootout], NOW)["hockey5"]["losses"], 1)

    def test_requires_an_active_period_and_consistent_goal_history(self):
        after_goal = game(2, 1, 0, [goal("UTA", 2)])
        incomplete = game(3, 1, 1, [goal("UTA", 1)])
        for row in (after_goal, incomplete, game(2, status="PRE"),
                    dict(game(2), clock={"secondsRemaining": 1175, "inIntermission": True}),
                    dict(game(2), clock={"secondsRemaining": 1200, "inIntermission": False})):
            with self.subTest(row=row):
                self.assertEqual(sum(observe_period_strategies({}, [row], NOW)["new"].values()), 0)

    def test_dates_follow_eastern_calendar_across_utc_midnight(self):
        rows = [{"status": "live", "kickoff_utc": "2026-12-03T02:37:00Z"}]
        self.assertEqual(scoreboard_dates(rows, {}, NOW), ["2026-12-02"])
        self.assertEqual(scoreboard_dates([], {}, NOW), [])
        self.assertEqual(scoreboard_dates([], {"x": {"date": "2026-12-02", "result": None}}, NOW), ["2026-12-02"])
