from __future__ import annotations

import json
import logging
import time
from typing import Any

import requests

from flight_monitor.collectors.cache import FileCache

logger = logging.getLogger("flight_monitor.collectors.base")


class CollectorError(Exception):
    """Базовое исключение для ошибок сбора данных."""


class NetworkError(CollectorError):
    """Ошибка сети, таймаут или HTTP-ошибка."""


class ParseError(CollectorError):
    """Неожиданный формат ответа от источника данных."""


class BaseHttpCollector:
    """Базовый HTTP-клиент с обработкой ошибок, повторными попытками и кэшированием."""

    def __init__(
        self,
        cache: FileCache | None = None,
        timeout_seconds: int = 15,
        max_retries: int = 3,
        backoff_factor: float = 1.0,
        session: requests.Session | None = None,
    ) -> None:
        self.cache = cache
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", "FlightMonitorService/1.0")

    def _make_cache_key(self, url: str, params: dict[str, Any] | None) -> str:
        params_str = json.dumps(params or {}, sort_keys=True, ensure_ascii=False)
        return f"{url}?{params_str}"

    def fetch_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        cache_key = self._make_cache_key(url, params)
        if use_cache and self.cache is not None:
            cached = self.cache.get(cache_key)
            if isinstance(cached, dict):
                logger.debug("JSON загружен из кэша: %s", url)
                return cached

        text = self._request_with_retry(url, params=params, headers=headers)
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ParseError(f"Ответ от {url} не является валидным JSON") from exc

        if not isinstance(data, dict):
            raise ParseError(f"Ожидался JSON-объект от {url}, получено: {type(data).__name__}")

        if use_cache and self.cache is not None:
            self.cache.set(cache_key, data)
        return data

    def fetch_text(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        use_cache: bool = True,
    ) -> str:
        cache_key = self._make_cache_key(url, params)
        if use_cache and self.cache is not None:
            cached = self.cache.get(cache_key)
            if isinstance(cached, str):
                logger.debug("Текст/CSV загружен из кэша: %s", url)
                return cached

        text = self._request_with_retry(url, params=params, headers=headers)
        if use_cache and self.cache is not None:
            self.cache.set(cache_key, text)
        return text

    def _request_with_retry(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = self.session.get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                return response.text
            except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as exc:
                last_error = exc
                logger.warning(
                    "Попытка %d/%d для %s не удалась: %s",
                    attempt,
                    self.max_retries,
                    url,
                    exc,
                )
                if attempt < self.max_retries:
                    delay = self.backoff_factor * (2 ** (attempt - 1))
                    if delay > 0:
                        time.sleep(delay)
            except requests.RequestException as exc:
                raise NetworkError(f"Сетевая ошибка при запросе {url}: {exc}") from exc

        raise NetworkError(
            f"Не удалось выполнить запрос {url} после {self.max_retries} попыток: {last_error}"
        ) from last_error
