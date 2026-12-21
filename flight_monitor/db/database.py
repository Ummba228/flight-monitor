from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from flight_monitor.db.migrations import apply_migrations

logger = logging.getLogger("flight_monitor.db")


@dataclass
class Zone:
    id: int
    name: str
    lamin: float
    lomin: float
    lamax: float
    lomax: float


class Database:
    """Слой работы с SQLite базой данных сервиса мониторинга авиарейсов."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.create_function("py_lower", 1, lambda s: s.lower() if s is not None else None)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> list[str]:
        with self.connect() as conn:
            return apply_migrations(conn)

    def add_zone(
        self,
        name: str,
        lamin: float,
        lomin: float,
        lamax: float,
        lomax: float,
    ) -> int:
        if lamin >= lamax or lomin >= lomax:
            raise ValueError("Некорректные координаты зоны: lamin < lamax и lomin < lomax")
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO zones (name, lamin, lomin, lamax, lomax)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    lamin = excluded.lamin,
                    lomin = excluded.lomin,
                    lamax = excluded.lamax,
                    lomax = excluded.lomax
                """,
                (name, lamin, lomin, lamax, lomax),
            )
            row = conn.execute("SELECT id FROM zones WHERE name = ?", (name,)).fetchone()
            return int(row["id"]) if row else int(cur.lastrowid or 0)

    def list_zones(self) -> list[Zone]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, name, lamin, lomin, lamax, lomax FROM zones ORDER BY id"
            ).fetchall()
            return [
                Zone(
                    id=int(r["id"]),
                    name=str(r["name"]),
                    lamin=float(r["lamin"]),
                    lomin=float(r["lomin"]),
                    lamax=float(r["lamax"]),
                    lomax=float(r["lomax"]),
                )
                for r in rows
            ]

    def get_zone_by_name(self, name: str) -> Zone | None:
        with self.connect() as conn:
            r = conn.execute(
                "SELECT id, name, lamin, lomin, lamax, lomax FROM zones WHERE py_lower(name) = py_lower(?)",
                (name,),
            ).fetchone()
            if not r:
                return None
            return Zone(
                id=int(r["id"]),
                name=str(r["name"]),
                lamin=float(r["lamin"]),
                lomin=float(r["lomin"]),
                lamax=float(r["lamax"]),
                lomax=float(r["lomax"]),
            )

    def save_airports(self, zone_id: int, airports: list[dict[str, Any]]) -> int:
        if not airports:
            return 0
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO airports (
                    zone_id, ident, iata_code, name, airport_type, iso_country, municipality, latitude, longitude, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(zone_id, ident) DO UPDATE SET
                    iata_code = excluded.iata_code,
                    name = excluded.name,
                    airport_type = excluded.airport_type,
                    iso_country = excluded.iso_country,
                    municipality = excluded.municipality,
                    latitude = excluded.latitude,
                    longitude = excluded.longitude
                """,
                [
                    (
                        zone_id,
                        a["ident"],
                        a.get("iata_code", ""),
                        a["name"],
                        a["airport_type"],
                        a.get("iso_country", ""),
                        a.get("municipality", ""),
                        float(a["latitude"]),
                        float(a["longitude"]),
                        a.get("source", "ourairports"),
                    )
                    for a in airports
                ],
            )
            return len(airports)

    def count_major_airports(self, zone_id: int) -> int:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM airports
                WHERE zone_id = ? AND airport_type IN ('large_airport', 'medium_airport')
                """,
                (zone_id,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def save_zone_snapshot(
        self,
        zone_id: int,
        captured_at: str,
        states: list[dict[str, Any]],
    ) -> int:
        aircraft_count = len(states)
        on_ground_count = sum(1 for s in states if s.get("on_ground"))
        airborne_count = aircraft_count - on_ground_count

        velocities = [float(s["velocity"]) for s in states if s.get("velocity") is not None]
        altitudes = [float(s["baro_altitude"]) for s in states if s.get("baro_altitude") is not None]
        avg_velocity = round(sum(velocities) / len(velocities), 2) if velocities else None
        avg_altitude = round(sum(altitudes) / len(altitudes), 2) if altitudes else None

        major_airports = max(1, self.count_major_airports(zone_id))
        load_index = round(aircraft_count / major_airports, 2)

        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO zone_snapshots (
                    zone_id, captured_at, aircraft_count, airborne_count, on_ground_count,
                    avg_velocity_ms, avg_altitude_m, load_index, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'opensky')
                ON CONFLICT(zone_id, captured_at) DO UPDATE SET
                    aircraft_count = excluded.aircraft_count,
                    airborne_count = excluded.airborne_count,
                    on_ground_count = excluded.on_ground_count,
                    avg_velocity_ms = excluded.avg_velocity_ms,
                    avg_altitude_m = excluded.avg_altitude_m,
                    load_index = excluded.load_index
                """,
                (
                    zone_id,
                    captured_at,
                    aircraft_count,
                    airborne_count,
                    on_ground_count,
                    avg_velocity,
                    avg_altitude,
                    load_index,
                ),
            )
            snap_row = conn.execute(
                "SELECT id FROM zone_snapshots WHERE zone_id = ? AND captured_at = ?",
                (zone_id, captured_at),
            ).fetchone()
            snapshot_id = int(snap_row["id"])

            conn.execute("DELETE FROM aircraft_states WHERE snapshot_id = ?", (snapshot_id,))
            if states:
                conn.executemany(
                    """
                    INSERT INTO aircraft_states (
                        snapshot_id, icao24, callsign, origin_country,
                        latitude, longitude, baro_altitude, velocity, on_ground
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            snapshot_id,
                            s["icao24"],
                            s.get("callsign", ""),
                            s.get("origin_country", ""),
                            s.get("latitude"),
                            s.get("longitude"),
                            s.get("baro_altitude"),
                            s.get("velocity"),
                            1 if s.get("on_ground") else 0,
                        )
                        for s in states
                    ],
                )
            return snapshot_id

    def log_collection_run(
        self,
        zone_id: int | None,
        source: str,
        status: str,
        records_saved: int = 0,
        error_message: str = "",
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO collection_runs (zone_id, source, status, records_saved, error_message)
                VALUES (?, ?, ?, ?, ?)
                """,
                (zone_id, source, status, records_saved, error_message),
            )

    def fetch_snapshot_rows(self, zone_name: str | None = None) -> list[dict[str, Any]]:
        query = """
            SELECT z.name AS zone, s.captured_at, s.aircraft_count, s.airborne_count,
                   s.on_ground_count, s.avg_velocity_ms, s.avg_altitude_m, s.load_index
            FROM zone_snapshots s
            JOIN zones z ON z.id = s.zone_id
        """
        params: tuple[Any, ...] = ()
        if zone_name:
            query += " WHERE py_lower(z.name) = py_lower(?)"
            params = (zone_name,)
        query += " ORDER BY s.captured_at ASC"
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def fetch_airports_summary(self, zone_name: str | None = None) -> list[dict[str, Any]]:
        query = """
            SELECT z.name AS zone,
                   COUNT(a.id) AS total_airports,
                   SUM(CASE WHEN a.airport_type IN ('large_airport', 'medium_airport') THEN 1 ELSE 0 END) AS major_airports
            FROM zones z
            LEFT JOIN airports a ON a.zone_id = z.id
        """
        params: tuple[Any, ...] = ()
        if zone_name:
            query += " WHERE py_lower(z.name) = py_lower(?)"
            params = (zone_name,)
        query += " GROUP BY z.id, z.name ORDER BY z.id"
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def fetch_aircraft_states_rows(self, zone_name: str | None = None) -> list[dict[str, Any]]:
        query = """
            SELECT z.name AS zone, s.captured_at, st.icao24, st.callsign,
                   st.origin_country, st.latitude, st.longitude,
                   st.baro_altitude, st.velocity, st.on_ground
            FROM aircraft_states st
            JOIN zone_snapshots s ON s.id = st.snapshot_id
            JOIN zones z ON z.id = s.zone_id
        """
        params: tuple[Any, ...] = ()
        if zone_name:
            query += " WHERE py_lower(z.name) = py_lower(?)"
            params = (zone_name,)
        query += " ORDER BY s.captured_at ASC"
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]
