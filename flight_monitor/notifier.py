from __future__ import annotations

import logging

import requests

from flight_monitor.config import TelegramConfig

logger = logging.getLogger("flight_monitor.notifier")


class TelegramNotifier:
    """Отправка сводок и алертов о загруженности в Telegram через Bot API."""

    def __init__(self, config: TelegramConfig, session: requests.Session | None = None) -> None:
        self.config = config
        self.session = session or requests.Session()

    def send_message(self, text: str) -> bool:
        if not self.config.enabled:
            logger.info("Telegram-уведомления отключены в конфигурации.")
            return False
        if not self.config.bot_token or not self.config.chat_id:
            logger.warning("Не заданы TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID.")
            return False

        url = f"https://api.telegram.org/bot{self.config.bot_token}/sendMessage"
        payload = {"chat_id": self.config.chat_id, "text": text, "parse_mode": "HTML"}
        try:
            resp = self.session.post(url, json=payload, timeout=10)
            resp.raise_for_status()
            logger.info("Уведомление успешно отправлено в Telegram.")
            return True
        except requests.RequestException as exc:
            logger.error("Ошибка отправки сообщения в Telegram: %s", exc)
            return False
