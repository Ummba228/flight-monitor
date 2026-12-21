from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from flight_monitor.analytics.analyzer import analyze_flight_data
from flight_monitor.analytics.charts import generate_charts
from flight_monitor.cli import cli
from flight_monitor.config import AppConfig, TelegramConfig, load_config
from flight_monitor.db.database import Database
from flight_monitor.notifier import TelegramNotifier
from flight_monitor.scheduler import run_periodic_monitoring
from flight_monitor.service import FlightMonitoringService


def _seed_sample_db(db: Database) -> int:
    db.init_schema()
    zone_id = db.add_zone("Москва", 54.5, 36.0, 56.8, 39.2)
    db.save_airports(
        zone_id,
        [
            {"ident": "UUEE", "iata_code": "SVO", "name": "Sheremetyevo", "airport_type": "large_airport", "iso_country": "RU", "municipality": "Moscow", "latitude": 55.97, "longitude": 37.41},
            {"ident": "UUDD", "iata_code": "DME", "name": "Domodedovo", "airport_type": "large_airport", "iso_country": "RU", "municipality": "Moscow", "latitude": 55.40, "longitude": 37.90},
        ],
    )
    # 8 снимков с 1 явным выбросом (90 бортов при норме 10..14)
    counts = [10, 12, 11, 13, 12, 11, 14, 90]
    for idx, cnt in enumerate(counts, start=1):
        states = [
            {
                "icao24": f"ac{idx:02d}{i:02d}",
                "callsign": f"AFL{i:03d}",
                "origin_country": "Russian Federation" if i % 2 == 0 else "Kazakhstan",
                "latitude": 55.7,
                "longitude": 37.6,
                "baro_altitude": 9500.0,
                "velocity": 220.0,
                "on_ground": (i == 0),
            }
            for i in range(cnt)
        ]
        db.save_zone_snapshot(zone_id, f"2026-12-21T0{idx}:00:00Z", states)
    return zone_id


def test_database_migrations_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "flights.db")
    first = db.init_schema()
    second = db.init_schema()
    assert len(first) >= 2
    assert second == []


def test_database_crud_and_invalid_bbox(tmp_path: Path) -> None:
    db = Database(tmp_path / "flights.db")
    zone_id = _seed_sample_db(db)
    assert zone_id > 0
    assert db.get_zone_by_name("москва") is not None
    assert db.count_major_airports(zone_id) == 2
    assert len(db.fetch_snapshot_rows("Москва")) == 8

    with pytest.raises(ValueError):
        db.add_zone("Bad", 60.0, 30.0, 50.0, 40.0)


def test_analytics_rolling_mean_and_outliers(tmp_path: Path) -> None:
    db = Database(tmp_path / "flights.db")
    _seed_sample_db(db)
    report = analyze_flight_data(
        snapshot_rows=db.fetch_snapshot_rows(),
        airports_summary_rows=db.fetch_airports_summary(),
        aircraft_rows=db.fetch_aircraft_states_rows(),
        rolling_window=3,
        iqr_multiplier=1.5,
    )
    assert not report.dynamics.empty
    assert "aircraft_rolling_mean" in report.dynamics.columns
    assert len(report.outliers) == 1
    assert int(report.outliers.iloc[0]["aircraft_count"]) == 90
    assert int(report.zone_summary.iloc[0]["major_airports"]) == 2
    assert len(report.top_countries) == 2


def test_analytics_empty_input() -> None:
    report = analyze_flight_data([], [], [])
    assert report.dynamics.empty
    assert report.zone_summary.empty


def test_generate_three_charts(tmp_path: Path) -> None:
    db = Database(tmp_path / "flights.db")
    _seed_sample_db(db)
    report = analyze_flight_data(
        db.fetch_snapshot_rows(),
        db.fetch_airports_summary(),
        db.fetch_aircraft_states_rows(),
    )
    paths = generate_charts(report, tmp_path / "charts")
    assert len(paths) == 3
    for p in paths:
        assert p.exists()
        assert p.stat().st_size > 1000


def test_load_config_from_json(tmp_path: Path) -> None:
    cfg_file = tmp_path / "cfg.json"
    cfg_file.write_text(json.dumps({"database_path": "my.db", "cache_ttl_seconds": 120}), encoding="utf-8")
    cfg = load_config(cfg_file)
    assert cfg.database_path == "my.db"
    assert cfg.cache_ttl_seconds == 120


def test_telegram_notifier(tmp_path: Path) -> None:
    disabled = TelegramNotifier(TelegramConfig(enabled=False))
    assert disabled.send_message("hi") is False

    session = MagicMock()
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    session.post.return_value = resp
    enabled = TelegramNotifier(TelegramConfig(enabled=True, bot_token="123:XYZ", chat_id="777"), session=session)
    assert enabled.send_message("alert") is True
    assert session.post.call_count == 1


def test_service_collect_and_report(tmp_path: Path) -> None:
    cfg = AppConfig(
        database_path=str(tmp_path / "srv.db"),
        cache_dir=str(tmp_path / "cache"),
        output_dir=str(tmp_path / "out"),
        log_file=str(tmp_path / "srv.log"),
    )
    opensky = MagicMock()
    opensky.fetch_zone_states.return_value = (
        "2026-12-21T10:00:00Z",
        [
            {"icao24": "aaa111", "callsign": "KZR101", "origin_country": "Kazakhstan", "latitude": 51.1, "longitude": 71.4, "baro_altitude": 10000.0, "velocity": 240.0, "on_ground": False}
        ],
    )
    ourairports = MagicMock()
    ourairports.fetch_airports_in_zone.return_value = [
        {"ident": "UACC", "iata_code": "NQZ", "name": "Nursultan Nazarbayev Intl", "airport_type": "large_airport", "iso_country": "KZ", "municipality": "Astana", "latitude": 51.02, "longitude": 71.46}
    ]
    notifier = MagicMock()

    service = FlightMonitoringService(cfg, opensky_collector=opensky, airports_collector=ourairports, notifier=notifier)
    service.db.init_schema()
    service.db.add_zone("Астана", 50.0, 70.0, 52.0, 73.0)
    stats = service.collect_all()
    assert stats["snapshots_saved"] == 1
    assert stats["aircraft_saved"] == 1
    assert stats["airports_saved"] == 1

    report, charts = service.build_report(save_charts=True, notify=True)
    assert len(charts) == 3
    assert not report.zone_summary.empty
    assert notifier.send_message.call_count == 1


def test_scheduler_single_run() -> None:
    fake_service = MagicMock()
    fake_service.collect_all.return_value = {"zones_processed": 1}
    runs = run_periodic_monitoring(fake_service, interval_minutes=1, max_runs=1)
    assert runs == 1
    assert fake_service.collect_all.call_count == 1
    assert fake_service.build_report.call_count == 1


def test_cli_full_workflow(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    db_path = tmp_path / "cli.db"
    cfg_path.write_text(
        json.dumps(
            {
                "database_path": str(db_path),
                "cache_dir": str(tmp_path / "cache"),
                "output_dir": str(tmp_path / "out"),
                "log_file": str(tmp_path / "cli.log"),
                "default_zones": [
                    {"name": "Лондон", "lamin": 50.8, "lomin": -1.2, "lamax": 52.2, "lomax": 0.8}
                ],
            }
        ),
        encoding="utf-8",
    )
    runner = CliRunner()

    r1 = runner.invoke(cli, ["--config", str(cfg_path), "init-db"])
    assert r1.exit_code == 0
    assert "Загружено зон по умолчанию: 1" in r1.output

    r2 = runner.invoke(
        cli,
        ["--config", str(cfg_path), "add-zone", "--name", "Стамбул", "--lamin", "40.3", "--lomin", "28.0", "--lamax", "41.8", "--lomax", "30.0"],
    )
    assert r2.exit_code == 0

    r3 = runner.invoke(cli, ["--config", str(cfg_path), "list-zones"])
    assert r3.exit_code == 0
    assert "Лондон" in r3.output
    assert "Стамбул" in r3.output

    db = Database(db_path)
    _seed_sample_db(db)

    r4 = runner.invoke(cli, ["--config", str(cfg_path), "report"])
    assert r4.exit_code == 0
    assert "Сводка по воздушным зонам" in r4.output

    csv_out = tmp_path / "snapshots.csv"
    r5 = runner.invoke(cli, ["--config", str(cfg_path), "export", "--format", "csv", "--output", str(csv_out)])
    assert r5.exit_code == 0
    assert csv_out.exists()
