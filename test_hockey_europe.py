import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from hockey_delivery import deliver_h2_variants
from hockey_europe import observe, pending_results, settle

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
        live = dict(fixture, id="42", league="SHL", in_play=True, score="0-1", stats={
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


    def test_delivery_and_verified_final_with_missing_shootout_winner(self):
        record = dict(league="DEL", teams=["Eisbaren Berlin", "Adler Mannheim"], favorite=0,
                      score=[0, 1], period=2, seconds_remaining=400, prematch=1.6,
                      observed_at=NOW.isoformat(), hockey2a=None, hockey2b=None)
        records = {"europe-42": record}
        state = {"europe_h2": records}
        channel = Mock(chat="hockey-live")
        channel.send.return_value = 22
        channel.edit.return_value = True
        persist = Mock()
        deliver_h2_variants(state, records.keys(), channel, persist, state_key="europe_h2")
        deliver_h2_variants(state, records.keys(), channel, persist, state_key="europe_h2")
        channel.send.assert_called_once()
        self.assertIn("H2A / H2B · DEL", channel.send.call_args.args[0])

        due = NOW + timedelta(hours=2)
        self.assertTrue(pending_results(records, due))
        result = dict(status="finished", fixture_id="europe-42", league="Germany Eishockey Liga",
                      home="Adler Mannheim", away="Eisbaren Berlin", final_score="2-2", overtime=True,
                      finished_at=(due - timedelta(minutes=5)).isoformat())
        settle(records, [dict(result, home="Different team")], due)
        self.assertIsNone(record["hockey2a"])
        settle(records, [result], due)
        self.assertTrue(record["hockey2a"])
        self.assertIsNone(record["hockey2b"])
        self.assertFalse(pending_results(records, due))
        deliver_h2_variants(state, set(), channel, persist, state_key="europe_h2")
        channel.edit.assert_called_once()
        text = channel.edit.call_args.args[1]
        self.assertIn("Pareggio nei regolamentari · ✅ Sì", text)
        self.assertIn("Vittoria finale · ⚪ Non verificabile", text)
