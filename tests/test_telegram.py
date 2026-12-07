import logging
import os
import unittest
from unittest.mock import Mock, patch

import requests

from telegram import send_telegram_message


class TelegramMessageTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(
            os.environ,
            {"TELEGRAM_BOT_TOKEN": "test-token", "TELEGRAM_CHAT_ID": "12345"},
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    @patch("telegram.requests.post")
    def test_sends_configured_message(self, post):
        response = Mock()
        response.json.return_value = {"ok": True}
        post.return_value = response

        self.assertTrue(send_telegram_message("test alert"))
        response.raise_for_status.assert_called_once_with()
        self.assertEqual(post.call_args.kwargs["data"], {
            "chat_id": "12345",
            "text": "test alert",
        })
        self.assertEqual(post.call_args.kwargs["timeout"], (3.05, 10))
        self.assertTrue(post.call_args.args[0].endswith("/sendMessage"))

    @patch("telegram.requests.post")
    def test_missing_configuration_returns_false(self, post):
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
        os.environ.pop("TELEGRAM_CHAT_ID", None)

        with self.assertLogs(level=logging.WARNING) as logs:
            self.assertFalse(send_telegram_message("test alert"))

        post.assert_not_called()
        self.assertIn("TELEGRAM_BOT_TOKEN", logs.output[0])

    @patch("telegram.requests.post", side_effect=requests.ConnectionError)
    def test_connection_error_returns_false(self, post):
        self.assertFalse(send_telegram_message("test alert"))
        post.assert_called_once()

    @patch("telegram.requests.post")
    def test_api_rejection_returns_false(self, post):
        response = Mock()
        response.json.return_value = {"ok": False}
        post.return_value = response

        self.assertFalse(send_telegram_message("test alert"))


if __name__ == "__main__":
    unittest.main()
