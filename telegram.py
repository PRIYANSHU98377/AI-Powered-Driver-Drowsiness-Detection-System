import logging
import os

import requests
from dotenv import load_dotenv


load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))


def send_telegram_message(message):
    """Send a Telegram message; return False for configuration or delivery errors."""
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        logging.warning(
            "Telegram is not configured. Set TELEGRAM_BOT_TOKEN and "
            "TELEGRAM_CHAT_ID in the project .env file."
        )
        return False

    url = "https://api.telegram.org/bot%s/sendMessage" % token
    try:
        response = requests.post(
            url,
            data={"chat_id": chat_id, "text": message},
            timeout=(3.05, 10),
        )
        response.raise_for_status()
        result = response.json()
    except requests.RequestException:
        logging.warning("Telegram message could not be delivered.")
        return False
    except ValueError:
        logging.warning("Telegram returned an invalid response.")
        return False

    if not isinstance(result, dict) or not result.get("ok"):
        logging.warning("Telegram rejected the message.")
        return False
    return True
