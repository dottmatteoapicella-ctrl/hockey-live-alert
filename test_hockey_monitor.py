import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from unittest.mock import patch

import hockey_monitor
from test_hockey_nhl import game


class HockeyMonitorTest(unittest.TestCase):
    def run_monitor(self, refresh_odds):
        env = {
            "HOCKEY_STATE_SECRET": "offline-test",
            "BIGBALLS_API_KEY": "offline-test",
            "MOVIODDS_API_KEY": "offline-test",
        }
        if refresh_odds is not None:
            env["HOCKEY_REFRESH_ODDS"] = refresh_odds

        state = {}
        urls = []
        output = io.StringIO()

        def response(request, **_):
            urls.append(request.full_url)
            response = io.BytesIO(b'{"data":[],"matches":[]}')
            response.status = 200
            return response

        with (
            patch.dict("os.environ", env, clear=True),
            patch.object(hockey_monitor, "load", return_value=state),
            patch.object(hockey_monitor, "save"),
            patch.object(hockey_monitor.urllib.request, "build_opener") as build_opener,
            redirect_stdout(output),
        ):
            build_opener.return_value.open.side_effect = response
            hockey_monitor.main()

        return urls, state, output.getvalue()

    def test_overnight_run_reuses_cached_odds_without_spending_moviodds_budget(self):
        urls, state, output = self.run_monitor("0")
        self.assertEqual(len(urls), 2)
        self.assertTrue(all(url.startswith("https://api.bigballsdata.com/") for url in urls))
        self.assertNotIn("odds_budget", state)
        self.assertNotIn("HOCKEY_DEL_ODDS", output)
        self.assertNotIn("HOCKEY_EUROPE", output)

    def test_manual_run_can_still_refresh_odds(self):
        urls, state, output = self.run_monitor(None)
        self.assertEqual(len(urls), 3)
        self.assertEqual(urls[-1], "https://moviodds.com/odds?sport=ice_hockey&stats=1")
        self.assertIn("HOCKEY_EUROPE", output)
        self.assertEqual(state["odds_budget"]["daily"], 1)
        self.assertIn('HOCKEY_DEL_ODDS {"rows": 0, "valid_prematch_fixtures": 0}', output)

    def test_period_monitor_uses_one_public_request_for_one_game_date(self):
        state = {}
        rows = [{"status": "live", "kickoff_utc": "2026-12-03T02:37:00Z"}]
        now = datetime(2026, 12, 3, 3, tzinfo=timezone.utc)
        with patch.object(hockey_monitor.urllib.request, "build_opener") as opener:
            fetch = opener.return_value.open
            fetch.return_value = io.BytesIO(json.dumps({"games": [game(2)]}).encode())
            hockey_monitor.monitor_periods(state, rows, now)
        fetch.assert_called_once()
        request = fetch.call_args.args[0]
        self.assertEqual(request.full_url, "https://api-web.nhle.com/v1/score/2026-12-02")
        self.assertIn("2026020447:hockey4", state["nhl_period_shadow"])
