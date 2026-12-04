import unittest
from datetime import datetime, timezone

from hockey_europe import observe

NOW = datetime(2026, 12, 4, 17, tzinfo=timezone.utc)


class HockeyEuropeTest(unittest.TestCase):
    def test_isolates_leagues_and_requires_explicit_fresh_clock_for_h2(self):
        state = {}
        fixture = {"league": "Sweden SHL", "home": "Lulea HF", "away": "Skelleftea AIK",
                   "kickoff_utc": "2026-12-04T18:00:00Z", "in_play": False,
                   "polled_at": "2026-12-04T16:59:30Z"}
        fixture["quotes"] = [
            {"group_id": "972", "market_id": "973", "group_name": "Game", "line": "To Win",
             "odds_dec": price, "side": fixture[side], "ts": "2026-12-04T16:55:00Z"}
            for side, price in (("home", 1.6), ("away", 2.3))
        ]
        report = observe(state, [fixture, dict(fixture, league="Sweden HockeyAllsvenskan"),
                                 dict(fixture, league="NHL")], NOW)
        self.assertEqual(report["SHL"]["valid_prematch_fixtures"], 1)
        self.assertEqual(sum(r["rows"] for r in report.values()), 1)
        self.assertNotIn("prematch", state)

        later = NOW.replace(hour=18, minute=12)
        live = dict(fixture, league="SHL", in_play=True, score="0-1", stats={
            "updated_at": "2026-12-04T18:11:50Z",
            "clock": {"period": 1, "minute": 7, "second": 42, "ticking": True, "counts_down": True},
        })
        report = observe(state, [live, dict(live, league="Finland Liiga")], later)
        self.assertEqual(report["SHL"]["h2_candidates"], 1)
        self.assertEqual(report["Liiga"]["live_with_score_and_clock"], 1)
        self.assertEqual(report["Liiga"]["live_with_favorite"], 0)

        live["stats"]["updated_at"] = "2026-12-04T18:05:00Z"
        report = observe(state, [live], later)
        self.assertEqual(report["SHL"]["live"], 1)
        self.assertEqual(report["SHL"]["live_with_score_and_clock"], 0)
