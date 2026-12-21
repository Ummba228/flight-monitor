from __future__ import annotations

import json
from pathlib import Path

import click
import pandas as pd

from flight_monitor.config import load_config
from flight_monitor.logger import setup_logging
from flight_monitor.scheduler import run_periodic_monitoring
from flight_monitor.service import FlightMonitoringService


def _get_service(config_path: str) -> FlightMonitoringService:
    config = load_config(config_path)
    setup_logging(config.log_file, config.log_level)
    return FlightMonitoringService(config)


@click.group()
@click.option("--config", "config_path", default="config.json", show_default=True, help="Путь к файлу конфигурации.")
@click.pass_context
def cli(ctx: click.Context, config_path: str) -> None:
    """CLI-сервис мониторинга авиарейсов и загруженности воздушного пространства."""
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config_path


@cli.command("init-db")
@click.option("--no-seed", is_flag=True, help="Не добавлять 5 зон мониторинга по умолчанию.")
@click.pass_context
def init_db(ctx: click.Context, no_seed: bool) -> None:
    """1. Инициализировать БД SQLite, применить миграции и добавить зоны."""
    service = _get_service(ctx.obj["config_path"])
    applied, seeded = service.init_database(seed_default_zones=not no_seed)
    click.echo(f"Применено миграций: {len(applied)} ({', '.join(applied) if applied else 'актуально'})")
    click.echo(f"Загружено зон по умолчанию: {seeded}")


@cli.command("add-zone")
@click.option("--name", required=True, help="Название зоны мониторинга.")
@click.option("--lamin", type=float, required=True, help="Минимальная широта.")
@click.option("--lomin", type=float, required=True, help="Минимальная долгота.")
@click.option("--lamax", type=float, required=True, help="Максимальная широта.")
@click.option("--lomax", type=float, required=True, help="Максимальная долгота.")
@click.pass_context
def add_zone(ctx: click.Context, name: str, lamin: float, lomin: float, lamax: float, lomax: float) -> None:
    """2. Добавить новую воздушную зону (bounding box)."""
    service = _get_service(ctx.obj["config_path"])
    service.db.init_schema()
    zone_id = service.db.add_zone(name=name, lamin=lamin, lomin=lomin, lamax=lamax, lomax=lomax)
    click.echo(f"Зона '{name}' сохранена (ID={zone_id}).")


@cli.command("list-zones")
@click.pass_context
def list_zones(ctx: click.Context) -> None:
    """3. Показать список отслеживаемых воздушных зон."""
    service = _get_service(ctx.obj["config_path"])
    service.db.init_schema()
    zones = service.db.list_zones()
    if not zones:
        click.echo("Список зон пуст. Выполните 'init-db' или 'add-zone'.")
        return
    for z in zones:
        click.echo(f"[{z.id}] {z.name} — lat: [{z.lamin}, {z.lamax}], lon: [{z.lomin}, {z.lomax}]")


@cli.command("fetch")
@click.option("--zone", default=None, help="Собрать данные только для указанной зоны.")
@click.option("--skip-airports", is_flag=True, help="Не загружать CSV аэропортов OurAirports.")
@click.option("--no-cache", is_flag=True, help="Игнорировать кэш и запросить свежие данные.")
@click.pass_context
def fetch_data(ctx: click.Context, zone: str | None, skip_airports: bool, no_cache: bool) -> None:
    """4. Собрать данные о самолётах (OpenSky API) и аэропортах (OurAirports CSV)."""
    service = _get_service(ctx.obj["config_path"])
    service.db.init_schema()
    stats = service.collect_all(
        zone_name=zone,
        include_airports=not skip_airports,
        use_cache=not no_cache,
    )
    click.echo(
        f"Готово! Зон: {stats['zones_processed']}, снимков: {stats['snapshots_saved']}, "
        f"самолётов: {stats['aircraft_saved']}, аэропортов: {stats['airports_saved']}, ошибок: {stats['errors']}"
    )


@cli.command("report")
@click.option("--zone", default=None, help="Построить отчёт только по одной зоне.")
@click.option("--no-charts", is_flag=True, help="Не сохранять графики matplotlib.")
@click.option("--notify", is_flag=True, help="Отправить сводку в Telegram.")
@click.pass_context
def build_report(ctx: click.Context, zone: str | None, no_charts: bool, notify: bool) -> None:
    """5. Провести анализ в pandas и построить 3 графика в matplotlib."""
    service = _get_service(ctx.obj["config_path"])
    service.db.init_schema()
    report, charts = service.build_report(zone_name=zone, save_charts=not no_charts, notify=notify)
    if report.zone_summary.empty:
        click.echo("Нет данных для анализа. Сначала выполните команду 'fetch'.")
        return

    click.echo("=== Сводка по воздушным зонам ===")
    click.echo(report.zone_summary.to_string(index=False))

    click.echo(f"\nНайдено выбросов трафика (IQR): {len(report.outliers)}")
    if not report.outliers.empty:
        click.echo(report.outliers.head(10).to_string(index=False))

    if charts:
        click.echo("\nСохранены графики:")
        for path in charts:
            click.echo(f" - {path}")


@cli.command("export")
@click.option("--format", "fmt", type=click.Choice(["csv", "json"]), default="csv", show_default=True)
@click.option("--output", "output_path", required=True, help="Путь к выходному файлу.")
@click.option("--zone", default=None, help="Фильтр по зоне.")
@click.pass_context
def export_data(ctx: click.Context, fmt: str, output_path: str, zone: str | None) -> None:
    """6. Экспортировать снимки загруженности зон в CSV или JSON."""
    service = _get_service(ctx.obj["config_path"])
    service.db.init_schema()
    rows = service.db.fetch_snapshot_rows(zone_name=zone)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "csv":
        pd.DataFrame(rows).to_csv(out, index=False, encoding="utf-8")
    else:
        out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    click.echo(f"Экспортировано {len(rows)} записей в {out}")


@cli.command("run-scheduler")
@click.option("--interval", type=int, default=None, help="Интервал запуска в минутах.")
@click.option("--max-runs", type=int, default=None, help="Ограничить число запусков.")
@click.pass_context
def run_scheduler_cmd(ctx: click.Context, interval: int | None, max_runs: int | None) -> None:
    """7. Запустить периодический мониторинг авиарейсов по расписанию."""
    service = _get_service(ctx.obj["config_path"])
    service.db.init_schema()
    minutes = interval if interval is not None else service.config.scheduler.interval_minutes
    count = run_periodic_monitoring(service, interval_minutes=minutes, max_runs=max_runs)
    click.echo(f"Планировщик завершил работу после {count} цикл(ов).")


if __name__ == "__main__":
    cli()
