# Сервис мониторинга авиарейсов и загруженности воздушного пространства (Вариант 12)

Python-сервис для сбора, хранения, анализа и визуализации воздушного трафика по отслеживаемым зонам из двух источников: **OpenSky Network REST API** и **OurAirports CSV**.

## Архитектура проекта

```mermaid
flowchart LR
    CLI[CLI / Scheduler<br/>click] --> SVC[FlightMonitoringService]
    SVC --> OS[OpenSkyCollector<br/>REST API + Retry + Cache]
    SVC --> OA[OurAirportsCollector<br/>CSV Parser + Retry + Cache]
    OS --> CACHE[(FileCache TTL)]
    OA --> CACHE
    SVC --> DB[(SQLite DB<br/>5 таблиц + миграции)]
    DB --> AN[Pandas Analyzer<br/>Динамика, Rolling Mean, IQR]
    AN --> CH[Matplotlib Charts<br/>3 графика PNG]
    AN --> TG[TelegramNotifier<br/>Bot API]
```

### Схема базы данных (SQLite + миграции)
1. `zones` — отслеживаемые воздушные зоны (координаты bounding box: `lamin`, `lomin`, `lamax`, `lomax`).
2. `airports` — аэропорты из OurAirports CSV внутри каждой зоны (`FK → zones.id`).
3. `zone_snapshots` — снимки трафика во времени: число самолётов, в воздухе, на земле, средняя скорость/высота, индекс загруженности (`FK → zones.id`).
4. `aircraft_states` — детальные состояния отдельных воздушных судов (`icao24`, `callsign`, `origin_country`, высота, скорость) (`FK → zone_snapshots.id`).
5. `collection_runs` — журнал запусков и ошибок сбора данных (миграция `002_add_collection_runs.sql`).

## Установка и запуск

```bash
python -m venv .venv
# Windows (PowerShell): .venv\Scripts\Activate.ps1
# Linux / macOS: source .venv/bin/activate
pip install -r requirements.txt
```

## Примеры CLI-команд (7 команд)

```bash
# 1. Инициализация БД, миграции и загрузка 5 зон по умолчанию
python -m flight_monitor init-db

# 2. Список отслеживаемых зон
python -m flight_monitor list-zones

# 3. Добавление своей зоны (например, Костанайская область)
python -m flight_monitor add-zone --name "Костанай" --lamin 51.0 --lomin 61.0 --lamax 54.5 --lomax 66.0

# 4. Сбор данных из OpenSky API и OurAirports CSV
python -m flight_monitor fetch

# 5. Анализ в pandas и построение 3 графиков в matplotlib (папка output/)
python -m flight_monitor report

# 6. Экспорт снимков загруженности в CSV или JSON
python -m flight_monitor export --format csv --output output/snapshots.csv

# 7. Периодический мониторинг по расписанию с уведомлениями в Telegram
python -m flight_monitor run-scheduler --interval 15
```

## Тестирование и покрытие

```bash
pytest
```

## Docker и Telegram

```bash
TELEGRAM_ENABLED=true TELEGRAM_BOT_TOKEN="токен" TELEGRAM_CHAT_ID="id" docker compose up -d --build
```
