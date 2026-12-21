from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from flight_monitor.analytics.analyzer import FlightAnalysisReport, analyze_flight_data
from flight_monitor.analytics.charts import generate_charts
from flight_monitor.collectors.base import CollectorError
from flight_monitor.collectors.cache import FileCache
from flight_monitor.collectors.opensky import OpenSkyCollector
from flight_monitor.collectors.ourairports import OurAirportsCollector
from flight_monitor.config import AppConfig
from flight_monitor.db.database import Database, Zone
from flight_monitor.notifier import TelegramNotifier

logger = logging.getLogger("flight_monitor.service")


class FlightMonitoringService:
    """Основной фасад сервиса мониторинга авиарейсов и загруженности зон."""

    def __init__(
        self,
        config: AppConfig,
        db: Database | None = None,
        opensky_collector: OpenSkyCollector | None = None,
        airports_collector: OurAirportsCollector | None = None,
        notifier: TelegramNotifier | None = None,
    ) -> None:
        self.config = config
        self.db = db or Database(config.database_path)
        cache = FileCache(config.cache_dir, ttl_seconds=config.cache_ttl_seconds)
        self.opensky_collector = opensky_collector or OpenSkyCollector(
            cache=cache,
            timeout_seconds=config.http.timeout_seconds,
            max_retries=config.http.max_retries,
            backoff_factor=config.http.backoff_factor,
            client_id=config.opensky.client_id,
            client_secret=config.opensky.client_secret,
        )
        self.airports_collector = airports_collector or OurAirportsCollector(
            cache=cache,
            timeout_seconds=config.http.timeout_seconds,
            max_retries=config.http.max_retries,
            backoff_factor=config.http.backoff_factor,
        )
        self.notifier = notifier or TelegramNotifier(config.telegram)

    def init_database(self, seed_default_zones: bool = True) -> tuple[list[str], int]:
        applied = self.db.init_schema()
        seeded = 0
        if seed_default_zones:
            for z in self.config.default_zones:
                self.db.add_zone(z.name, z.lamin, z.lomin, z.lamax, z.lomax)
                seeded += 1
        return applied, seeded

    def collect_all(
        self,
        zone_name: str | None = None,
        include_airports: bool = True,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        zones: list[Zone]
        if zone_name:
            found = self.db.get_zone_by_name(zone_name)
            zones = [found] if found else []
        else:
            zones = self.db.list_zones()

        stats = {
            "zones_processed": 0,
            "airports_saved": 0,
            "snapshots_saved": 0,
            "aircraft_saved": 0,
            "errors": 0,
        }

        for zone in zones:
            stats["zones_processed"] += 1

            if include_airports:
                try:
                    airports = self.airports_collector.fetch_airports_in_zone(
                        csv_url=self.config.ourairports_csv_url,
                        lamin=zone.lamin,
                        lomin=zone.lomin,
                        lamax=zone.lamax,
                        lomax=zone.lomax,
                        use_cache=use_cache,
                    )
                    saved_ap = self.db.save_airports(zone.id, airports)
                    self.db.log_collection_run(zone.id, "ourairports", "OK", saved_ap)
                    stats["airports_saved"] += saved_ap
                except CollectorError as exc:
                    logger.error("Ошибка загрузки аэропортов для зоны %s: %s", zone.name, exc)
                    self.db.log_collection_run(zone.id, "ourairports", "ERROR", 0, str(exc))
                    stats["errors"] += 1

            try:
                captured_at, states = self.opensky_collector.fetch_zone_states(
                    lamin=zone.lamin,
                    lomin=zone.lomin,
                    lamax=zone.lamax,
                    lomax=zone.lomax,
                    use_cache=use_cache,
                )
                self.db.save_zone_snapshot(zone.id, captured_at, states)
                self.db.log_collection_run(zone.id, "opensky", "OK", len(states))
                stats["snapshots_saved"] += 1
                stats["aircraft_saved"] += len(states)
            except CollectorError as exc:
                logger.error("Ошибка сбора OpenSky для зоны %s: %s", zone.name, exc)
                self.db.log_collection_run(zone.id, "opensky", "ERROR", 0, str(exc))
                stats["errors"] += 1

        return stats

    def build_report(
        self,
        zone_name: str | None = None,
        save_charts: bool = True,
        notify: bool = False,
    ) -> tuple[FlightAnalysisReport, list[Path]]:
        snapshots = self.db.fetch_snapshot_rows(zone_name=zone_name)
        airports = self.db.fetch_airports_summary(zone_name=zone_name)
        aircraft = self.db.fetch_aircraft_states_rows(zone_name=zone_name)

        report = analyze_flight_data(
            snapshot_rows=snapshots,
            airports_summary_rows=airports,
            aircraft_rows=aircraft,
            rolling_window=self.config.analytics.rolling_window,
            iqr_multiplier=self.config.analytics.iqr_multiplier,
        )

        chart_paths: list[Path] = []
        if save_charts and not report.dynamics.empty:
            chart_paths = generate_charts(report, self.config.output_dir)

        if notify and not report.zone_summary.empty:
            lines = ["<b>Отчёт мониторинга авиарейсов и загруженности зон</b>"]
            for _, row in report.zone_summary.iterrows():
                lines.append(
                    f"• {row['zone']}: ср. {row['avg_aircraft']} бортов "
                    f"(макс {row['max_aircraft']}), индекс загрузки {row['avg_load_index']}"
                )
            if not report.outliers.empty:
                lines.append(f"\n⚠️ Обнаружено пиков/выбросов трафика: {len(report.outliers)}")
            self.notifier.send_message("\n".join(lines))

        return report, chart_paths
