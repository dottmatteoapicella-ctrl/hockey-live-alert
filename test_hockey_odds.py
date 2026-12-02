import unittest
from datetime import datetime,timezone
from hockey_odds import del_odds_coverage, favorite, prematch

class OddsTest(unittest.TestCase):
    def test_strict(self):
        now=datetime(2026,11,27,19,tzinfo=timezone.utc)
        row=dict(league="NHL",in_play=False,home="Boston Bruins",away="Toronto Maple Leafs",kickoff_utc="2026-11-27T20:00:00Z",polled_at="2026-11-27T18:59:00Z")
        row["quotes"]=[dict(group_id=972,market_id=973,group_name="Game",line="To Win",suspended=False,side=t,odds_dec=p,ts="2026-11-27T18:55:00Z") for t,p in [(row["home"],1.6),(row["away"],2.3)]]
        record=prematch(row,now)
        self.assertIsNotNone(record)
        self.assertEqual(favorite(row,[record]),(0,[1.6,2.3]))
        self.assertIsNone(favorite(row,[record,record]))
        row["quotes"][0]["suspended"]=None
        self.assertIsNotNone(prematch(row,now))
        row["quotes"][0]["suspended"]=True
        self.assertIsNone(prematch(row,now))
        row["quotes"][0]["suspended"]=None
        row["quotes"][0]["phase"]="live"
        self.assertIsNone(prematch(row,now))
        row["quotes"][0]["phase"]=None
        row["quotes"][0]["ts"]="2026-11-27T15:00:00Z"
        self.assertIsNone(prematch(row,now))

    def test_del_coverage_counts_unique_fixtures_with_valid_prematch_quotes(self):
        now = datetime(2026, 12, 2, 17, tzinfo=timezone.utc)
        row = {
            "league": " Germany Eishockey Liga ",
            "home": "Eisbären Berlin",
            "away": "Adler Mannheim",
            "kickoff_utc": "2026-12-02T18:00:00Z",
            "polled_at": "2026-12-02T16:59:00Z",
            "in_play": False,
            "quotes": [
                {
                    "group_id": 972,
                    "market_id": 973,
                    "group_name": "Game",
                    "line": "To Win",
                    "suspended": False,
                    "side": side,
                    "odds_dec": price,
                    "ts": "2026-12-02T16:55:00Z",
                }
                for side, price in (("Eisbären Berlin", 1.6), ("Adler Mannheim", 2.3))
            ],
        }
        rows = [
            row,
            dict(row, league="DEL"),
            dict(row, league="DEL2"),
            dict(row, league="NHL"),
            dict(row, kickoff_utc="2026-12-02T18:30:00Z", in_play=True),
            dict(row, kickoff_utc="2026-12-02T19:00:00Z", quotes=row["quotes"][:1]),
            dict(row, kickoff_utc="2026-12-02T19:30:00Z", stale=True),
        ]
        self.assertEqual(del_odds_coverage(rows, now), {"rows": 5, "valid_prematch_fixtures": 1})
        self.assertIsNone(prematch(row, now))
