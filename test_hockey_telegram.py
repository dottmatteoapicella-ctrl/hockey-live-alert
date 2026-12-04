import io
import unittest
from urllib.error import HTTPError
from unittest.mock import patch
from hockey_telegram import Telegram

class TelegramTest(unittest.TestCase):
    def test_delivery_id(self):
        t=Telegram("unused","unused")
        for value in (None,False,True,0,-1,"12",12):
            with patch.object(t,"call",return_value={"message_id":value}):
                self.assertEqual(t.send("test"),12 if type(value) is int and value==12 else None)

    def test_edit_accepts_message_that_already_has_expected_text(self):
        response = io.BytesIO(b'{"ok":false,"description":"Bad Request: message is not modified"}')
        error = HTTPError("https://api.telegram.org/", 400, "Bad Request", None, response)
        with patch("hockey_telegram.urllib.request.urlopen", side_effect=error):
            self.assertTrue(Telegram("unused", "unused").edit(12, "test"))
