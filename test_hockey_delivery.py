import unittest
from unittest.mock import Mock
from hockey_delivery import deliver_h2, deliver_h2_variants

class DeliveryTest(unittest.TestCase):
    def test_delivery(self):
        state={"prematch":{"x":{"teams":["home","away"],"prices":{"home":1.5,"away":2.5},"start":"2026-11-27T20:00:00+00:00","captured":"2026-11-27T19:00:00+00:00"}}}
        row={"id":1,"status":"live","home":"Home","away":"Away","kickoff_utc":"2026-11-27T20:00:00+00:00","score":{"home":0,"away":0}}
        tg=Mock()
        tg.send.return_value=12
        tg.edit.return_value=True
        channel=Mock(chat="hockey-channel")
        channel.send.return_value=25
        channel.edit.return_value=True
        persist=Mock()
        deliver_h2(state,[row],tg,persist,True)
        tg.send.assert_not_called()
        row["score"]["away"]=1
        deliver_h2(state,[row],tg,persist)
        tg.send.assert_not_called()
        deliver_h2(state,[row,row],tg,persist,True,channel=channel)
        tg.send.assert_called_once()
        channel.send.assert_called_once_with(tg.send.call_args.args[0])
        row.update(status="finished",score={"home":3,"away":2})
        deliver_h2(state,[row],tg,persist,True,channel=channel)
        tg.edit.assert_not_called()
        channel.edit.assert_not_called()
        deliver_h2(state,[row,row],tg,persist,True,True,channel=channel)
        tg.edit.assert_called_once()
        channel.edit.assert_called_once_with(25,tg.edit.call_args.args[1])
        self.assertTrue(state["alerts"]["1:hockey2"]["result"])


class VariantDeliveryTest(unittest.TestCase):
    def setUp(self):
        self.record = {
            "teams": ["UTA", "WPG"], "favorite": 0, "prematch": 1.65,
            "period": 2, "seconds_remaining": 950, "score": [0, 1],
            "hockey2a": None, "hockey2b": None,
        }
        self.state = {"nhl_h2_shadow": {"42": self.record}}
        self.channel = Mock(chat="hockey-channel")
        self.channel.send.return_value = 456
        self.channel.edit.return_value = True
        self.persist = Mock()

    def deliver(self, keys):
        deliver_h2_variants(self.state, keys, self.channel, self.persist)

    def test_one_notification_and_one_edit_for_both_results(self):
        self.deliver({"42"})
        self.assertIn("Periodo 2 · 15:50", self.channel.send.call_args.args[0])
        self.deliver({"42"})
        self.channel.send.assert_called_once()
        self.record.update(hockey2a=True, hockey2b=False)
        self.deliver(set())
        self.deliver(set())
        self.channel.edit.assert_called_once()
        message_id, text = self.channel.edit.call_args.args
        self.assertEqual(message_id, 456)
        self.assertIn("Pareggio nei regolamentari · ✅ Sì", text)
        self.assertIn("Vittoria finale · ❌ No", text)

    def test_ambiguous_send_is_reserved_before_delivery(self):
        self.channel.send.return_value = None
        self.deliver({"42"})
        self.deliver({"42"})
        self.channel.send.assert_called_once()
        self.assertEqual(self.record["telegram"], {"chat_id": "hockey-channel"})
        self.persist.assert_called_once()

    def test_old_cases_stay_in_statistics_and_failed_edits_retry(self):
        self.deliver(set())
        self.channel.send.assert_not_called()
        self.deliver({"42"})
        self.record["hockey2b"] = False
        self.channel.edit.side_effect = [False, True]
        self.deliver(set())
        self.assertEqual(self.record["telegram"]["results"], [None, None])
        self.deliver(set())
        self.assertEqual(self.record["telegram"]["results"], [None, False])
        self.assertIn("Pareggio nei regolamentari · ⚪ Non verificabile", self.channel.edit.call_args.args[1])
