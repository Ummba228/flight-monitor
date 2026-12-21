from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class HttpConfig:
    timeout_seconds: int = 15
    max_retries: int = 3
    backoff_factor: float = 1.0


@dataclass
class OpenSkyAuthConfig:
    client_id: str = ""
    client_secret: str = ""


@dataclass
class AnalyticsConfig:
    rolling_window: int = 3
    iqr_multiplier: float = 1.5
    high_load_threshold: int = 80


@dataclass
class SchedulerConfig:
    interval_minutes: int = 15


@dataclass
class TelegramConfig:
    enabled: bool = False
    bot_token: str = ""
    chat_id: str = ""


@dataclass
class ZoneSeed:
    name: str
    lamin: float
    lomin: float
    lamax: float
    lomax: float


@dataclass
class AppConfig:
    database_path: str = "data/flight_monitor.db"
    cache_dir: str = "cache"
    cache_ttl_seconds: int = 300
    output_dir: str = "output"
    log_file: str = "logs/flight_monitor.log"
    log_level: str = "INFO"
    ourairports_csv_url: str = "https://davidmegginson.github.io/ourairports-data/airports.csv"
    opensky: OpenSkyAuthConfig = field(default_factory=OpenSkyAuthConfig)
    http: HttpConfig = field(default_factory=HttpConfig)
    analytics: AnalyticsConfig = field(default_factory=AnalyticsConfig)
    scheduler: SchedulerConfig = field(default_factory=SchedulerConfig)
    telegram: TelegramConfig = field(default_factory=TelegramConfig)
    default_zones: list[ZoneSeed] = field(default_factory=list)


def load_config(config_path: str | Path = "config.json") -> AppConfig:
    """Загружает конфигурацию из JSON-файла с возможностью переопределения через env."""
    path = Path(config_path)
    raw: dict[str, Any] = {}
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))

    http_raw = raw.get("http", {})
    opensky_raw = raw.get("opensky", {})
    analytics_raw = raw.get("analytics", {})
    scheduler_raw = raw.get("scheduler", {})
    telegram_raw = raw.get("telegram", {})
    zones_raw = raw.get("default_zones", [])

    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", telegram_raw.get("bot_token", ""))
    chat_id = os.getenv("TELEGRAM_CHAT_ID", telegram_raw.get("chat_id", ""))
    tg_enabled_env = os.getenv("TELEGRAM_ENABLED")
    tg_enabled = (
        tg_enabled_env.lower() == "true"
        if tg_enabled_env is not None
        else bool(telegram_raw.get("enabled", False))
    )

    return AppConfig(
        database_path=os.getenv("DATABASE_PATH", raw.get("database_path", "data/flight_monitor.db")),
        cache_dir=os.getenv("CACHE_DIR", raw.get("cache_dir", "cache")),
        cache_ttl_seconds=int(raw.get("cache_ttl_seconds", 300)),
        output_dir=os.getenv("OUTPUT_DIR", raw.get("output_dir", "output")),
        log_file=raw.get("log_file", "logs/flight_monitor.log"),
        log_level=os.getenv("LOG_LEVEL", raw.get("log_level", "INFO")),
        ourairports_csv_url=raw.get(
            "ourairports_csv_url",
            "https://davidmegginson.github.io/ourairports-data/airports.csv",
        ),
        opensky=OpenSkyAuthConfig(
            client_id=os.getenv("OPENSKY_CLIENT_ID", opensky_raw.get("client_id", "")),
            client_secret=os.getenv("OPENSKY_CLIENT_SECRET", opensky_raw.get("client_secret", "")),
        ),
        http=HttpConfig(
            timeout_seconds=int(http_raw.get("timeout_seconds", 15)),
            max_retries=int(http_raw.get("max_retries", 3)),
            backoff_factor=float(http_raw.get("backoff_factor", 1.0)),
        ),
        analytics=AnalyticsConfig(
            rolling_window=int(analytics_raw.get("rolling_window", 3)),
            iqr_multiplier=float(analytics_raw.get("iqr_multiplier", 1.5)),
            high_load_threshold=int(analytics_raw.get("high_load_threshold", 80)),
        ),
        scheduler=SchedulerConfig(
            interval_minutes=int(scheduler_raw.get("interval_minutes", 15)),
        ),
        telegram=TelegramConfig(
            enabled=tg_enabled,
            bot_token=bot_token,
            chat_id=chat_id,
        ),
        default_zones=[
            ZoneSeed(
                name=z["name"],
                lamin=float(z["lamin"]),
                lomin=float(z["lomin"]),
                lamax=float(z["lamax"]),
                lomax=float(z["lomax"]),
            )
            for z in zones_raw
        ],
    )
