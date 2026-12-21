from __future__ import annotations

import logging
import time

from flight_monitor.service import FlightMonitoringService

logger = logging.getLogger("flight_monitor.scheduler")


def run_periodic_monitoring(
    service: FlightMonitoringService,
    interval_minutes: int,
    max_runs: int | None = None,
) -> int:
    """Запускает сбор снимков воздушного трафика и отчётов по расписанию."""
    runs = 0
    logger.info("Запуск планировщика: интервал %d мин.", interval_minutes)
    try:
        while max_runs is None or runs < max_runs:
            runs += 1
            logger.info("Цикл мониторинга #%d", runs)
            stats = service.collect_all(include_airports=(runs == 1), use_cache=False)
            logger.info("Сбор завершён: %s", stats)
            service.build_report(save_charts=True, notify=True)
            if max_runs is not None and runs >= max_runs:
                break
            time.sleep(max(1, interval_minutes * 60))
    except KeyboardInterrupt:
        logger.info("Планировщик остановлен пользователем.")
    return runs
