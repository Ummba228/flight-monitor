-- 001: Начальная схема БД (4 связанные таблицы для мониторинга авиарейсов)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS zones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    lamin REAL NOT NULL,
    lomin REAL NOT NULL,
    lamax REAL NOT NULL,
    lomax REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS airports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zone_id INTEGER NOT NULL,
    ident TEXT NOT NULL,
    iata_code TEXT DEFAULT '',
    name TEXT NOT NULL,
    airport_type TEXT NOT NULL,
    iso_country TEXT DEFAULT '',
    municipality TEXT DEFAULT '',
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    source TEXT NOT NULL DEFAULT 'ourairports',
    FOREIGN KEY (zone_id) REFERENCES zones(id) ON DELETE CASCADE,
    UNIQUE (zone_id, ident)
);

CREATE TABLE IF NOT EXISTS zone_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zone_id INTEGER NOT NULL,
    captured_at TEXT NOT NULL,
    aircraft_count INTEGER NOT NULL,
    airborne_count INTEGER NOT NULL,
    on_ground_count INTEGER NOT NULL,
    avg_velocity_ms REAL,
    avg_altitude_m REAL,
    load_index REAL,
    source TEXT NOT NULL DEFAULT 'opensky',
    FOREIGN KEY (zone_id) REFERENCES zones(id) ON DELETE CASCADE,
    UNIQUE (zone_id, captured_at)
);

CREATE TABLE IF NOT EXISTS aircraft_states (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER NOT NULL,
    icao24 TEXT NOT NULL,
    callsign TEXT DEFAULT '',
    origin_country TEXT DEFAULT '',
    latitude REAL,
    longitude REAL,
    baro_altitude REAL,
    velocity REAL,
    on_ground INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (snapshot_id) REFERENCES zone_snapshots(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_airports_zone ON airports(zone_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_zone_time ON zone_snapshots(zone_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_states_snapshot ON aircraft_states(snapshot_id);
