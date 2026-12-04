import unittest
from datetime import datetime, timezone

from hockey_nhl import observe_h2_variants, observe_period_strategies, scoreboard_dates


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


class NHLH2VariantsTest(unittest.TestCase):
    def setUp(self):
        self.state = {"prematch": {"fixture": {
            "teams": ["utahmammoth", "winnipegjets"],
            "prices": {"utahmammoth": 1.65, "winnipegjets": 2.45},
            "start": "2026-12-03T02:00:00Z",
            "captured": "2026-12-03T01:57:00Z",
        }}}
        self.first_goal = dict(goal("WPG", 1), timeInPeriod="08:34")
        self.signal = dict(game(2, 0, 1, [self.first_goal]), startTimeUTC="2026-12-03T02:00:00Z")

    def test_exact_deficit_and_verified_period_clock(self):
        cases = [
            dict(self.signal, clock={"inIntermission": True, "secondsRemaining": 1175}),
            dict(self.signal, clock={"inIntermission": False, "secondsRemaining": 0}),
            dict(self.signal, periodDescriptor={"number": 3, "periodType": "REG"}),
            dict(self.signal, awayTeam={"abbrev": "WPG", "score": 2}, goals=[self.first_goal] * 2),
            dict(self.signal, startTimeUTC="2026-12-03T05:00:00Z"),
        ]
        for invalid in cases:
            with self.subTest(game=invalid):
                self.assertEqual(observe_h2_variants(self.state, [invalid], NOW)["new"], 0)
        self.state["prematch"]["fixture"]["prices"]["utahmammoth"] = 1.81
        self.assertEqual(observe_h2_variants(self.state, [self.signal], NOW)["new"], 0)
        self.state["prematch"]["fixture"]["prices"]["utahmammoth"] = 1.80
        self.assertEqual(observe_h2_variants(self.state, [self.signal, self.signal], NOW)["new"], 1)

    def test_regulation_tie_then_loss_settles_variants_differently(self):
        observe_h2_variants(self.state, [self.signal], NOW)
        scores = [
            dict(goal("WPG", 3), timeInPeriod="10:20"),
            self.first_goal,
            dict(goal("UTA", 2), timeInPeriod="04:53"),
        ]
        result = observe_h2_variants(self.state, [game(3, 1, 2, scores, "OFF")], NOW)
        self.assertEqual(result["hockey2a"]["wins"], 1)
        self.assertEqual(result["hockey2b"]["losses"], 1)
        self.assertNotIn("alerts", self.state)

    def test_shootout_win_includes_the_regulation_tie(self):
        observe_h2_variants(self.state, [self.signal], NOW)
        final = game(3, 2, 1, status="OFF")
        final["periodDescriptor"] = {"number": 5, "periodType": "SO"}
        report = observe_h2_variants(self.state, [final], NOW)
        self.assertEqual(report["hockey2a"]["wins"], 1)
        self.assertEqual(report["hockey2b"]["wins"], 1)

    def test_final_deficit_with_missing_history_leaves_tie_unverified(self):
        observe_h2_variants(self.state, [self.signal], NOW)
        goals = [self.first_goal, goal("WPG", 2), goal("UTA", 3)]
        report = observe_h2_variants(self.state, [game(3, 1, 2, goals, "OFF")], NOW)
        self.assertEqual(report["hockey2a"]["pending"], 1)
        self.assertEqual(report["hockey2b"]["losses"], 1)
        goals[1]["timeInPeriod"] = "04:10"
        goals[2]["timeInPeriod"] = "14:20"
        report = observe_h2_variants(self.state, [game(3, 1, 2, goals, "OFF")], NOW)
        self.assertEqual(report["hockey2a"]["losses"], 1)

    def test_pending_h2_dates_keep_scoreboard_lookup_active(self):
        observe_h2_variants(self.state, [self.signal], NOW)
        record = self.state["nhl_h2_shadow"]["2026020447"]
        self.assertEqual(scoreboard_dates([], {}, NOW, [record["date"]]), ["2026-12-02"])
