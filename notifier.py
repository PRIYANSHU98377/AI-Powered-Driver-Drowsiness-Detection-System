import logging
import os
import time
import threading
import requests
from dotenv import load_dotenv


load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))


def _send_telegram_request(token, method, data, files=None):
    url = "https://api.telegram.org/bot%s/%s" % (token, method)
    try:
        response = requests.post(url, data=data, files=files, timeout=(3.05, 10))
        response.raise_for_status()
        result = response.json()
    except requests.RequestException:
        logging.warning("Telegram %s request could not be delivered.", method)
        return False
    except ValueError:
        logging.warning("Telegram returned an invalid response for %s.", method)
        return False

    if not isinstance(result, dict) or not result.get("ok"):
        logging.warning("Telegram rejected the %s request.", method)
        return False
    return True


class Notifier:
    """Sends Telegram (and optional WhatsApp via Twilio) messages."""

    def __init__(self, cooldown=60):
        self.cooldown = cooldown
        self.last = 0
        self._lock = threading.Lock()

    def send(self, text, photo=None, location=None):
        with self._lock:
            now = time.time()
            if now - self.last < self.cooldown:
                return
            self.last = now
            threading.Thread(
                target=self._send,
                args=(text, photo, location),
                daemon=True,
            ).start()

    def _send(self, text, photo=None, location=None):
        token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
        chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
        if token and chat_id:
            caption = text
            if location:
                lat = location["lat"]
                lon = location["lon"]
                caption += "\n\nLocation: https://maps.google.com/?q=%s,%s" % (
                    lat,
                    lon,
                )

            if photo:
                _send_telegram_request(
                    token,
                    "sendPhoto",
                    {"chat_id": chat_id, "caption": caption},
                    files={"photo": ("driver_snapshot.jpg", photo, "image/jpeg")},
                )
            else:
                _send_telegram_request(
                    token,
                    "sendMessage",
                    {"chat_id": chat_id, "text": caption},
                )

            if location:
                _send_telegram_request(
                    token,
                    "sendLocation",
                    {
                        "chat_id": chat_id,
                        "latitude": location["lat"],
                        "longitude": location["lon"],
                    },
                )
        else:
            logging.warning(
                "Telegram is not configured. Set TELEGRAM_BOT_TOKEN and "
                "TELEGRAM_CHAT_ID in the project .env file."
            )

        sid = os.getenv("TWILIO_SID")
        auth = os.getenv("TWILIO_AUTH_TOKEN")
        to = os.getenv("TWILIO_WHATSAPP_TO")
        frm = os.getenv("TWILIO_WHATSAPP_FROM")
        if sid and auth and to and frm:
            try:
                requests.post(
                    "https://api.twilio.com/2010-04-01/Accounts/%s/Messages.json" % sid,
                    data={"From": frm, "To": to, "Body": text},
                    auth=(sid, auth), timeout=10)
            except Exception as e:
                print("[WhatsApp] failed:", e)
