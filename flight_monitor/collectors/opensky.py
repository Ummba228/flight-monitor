from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

import requests

from flight_monitor.collectors.base import BaseHttpCollector, NetworkError, ParseError
from flight_monitor.collectors.cache import FileCache

logger = logging.getLogger("flight_monitor.collectors.opensky")

OPENSKY_STATES_URL = "https://opensky-network.org/api/states/all"
OPENSKY_TOKEN_URL = (
    "https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token"
)


class OpenSkyCollector(BaseHttpCollector):
    """Сборщик данных о воздушных судах в зоне через OpenSky Network REST API."""

    def __init__(
        self,
        cache: FileCache | None = None,
        timeout_seconds: int = 15,
        max_retries: int = 3,
        backoff_factor: float = 1.0,
        client_id: str = "",
        client_secret: str = "",
        session: requests.Session | None = None,
    ) -> None:
        super().__init__(
            cache=cache,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            backoff_factor=backoff_factor,
            session=session,
        )
        self.client_id = client_id
        self.client_secret = client_secret
        self._access_token: str = ""
        self._token_expires_at: float = 0.0

    def _get_auth_headers(self) -> dict[str, str]:
        if not self.client_id or not self.client_secret:
            return {}
        now = time.time()
        if self._access_token and now < self._token_expires_at:
            return {"Authorization": f"Bearer {self._access_token}"}
        try:
            resp = self.session.post(
                OPENSKY_TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            token_data = resp.json()
            self._access_token = str(token_data["access_token"])
            expires_in = int(token_data.get("expires_in", 1800))
            self._token_expires_at = now + max(60, expires_in - 60)
            return {"Authorization": f"Bearer {self._access_token}"}
        except (requests.RequestException, ValueError, KeyError) as exc:
            raise NetworkError(f"Не удалось получить OAuth2-токен OpenSky: {exc}") from exc

    def fetch_zone_states(
        self,
        lamin: float,
        lomin: float,
        lamax: float,
        lomax: float,
        use_cache: bool = True,
    ) -> tuple[str, list[dict[str, Any]]]:
        params = {
            "lamin": lamin,
            "lomin": lomin,
            "lamax": lamax,
            "lomax": lomax,
        }
        headers = self._get_auth_headers()
        payload = self.fetch_json(
            OPENSKY_STATES_URL,
            params=params,
            headers=headers or None,
            use_cache=use_cache,
        )

        if "time" not in payload:
            raise ParseError("В ответе OpenSky отсутствует поле 'time'")

        raw_time = payload.get("time")
        try:
            captured_at = datetime.fromtimestamp(int(raw_time), tz=timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
        except (TypeError, ValueError) as exc:
            raise ParseError(f"Некорректный timestamp от OpenSky: {raw_time}") from exc

        raw_states = payload.get("states")
        if raw_states is None:
            return captured_at, []
        if not isinstance(raw_states, list):
            raise ParseError("Поле 'states' в ответе OpenSky должно быть списком или null")

        states: list[dict[str, Any]] = []
        for item in raw_states:
            if not isinstance(item, list) or len(item) < 10:
                continue
            states.append(
                {
                    "icao24": str(item[0] or "").strip(),
                    "callsign": str(item[1] or "").strip(),
                    "origin_country": str(item[2] or "").strip(),
                    "longitude": float(item[5]) if item[5] is not None else None,
                    "latitude": float(item[6]) if item[6] is not None else None,
                    "baro_altitude": float(item[7]) if item[7] is not None else None,
                    "on_ground": bool(item[8]),
                    "velocity": float(item[9]) if item[9] is not None else None,
                }
            )
        logger.info("OpenSky: получено %d бортов в зоне (время %s)", len(states), captured_at)
        return captured_at, states
