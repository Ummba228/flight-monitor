from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger("flight_monitor.db.migrations")

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def apply_migrations(conn: sqlite3.Connection, migrations_dir: Path | None = None) -> list[str]:
    """Применяет все неприменённые SQL-миграции по порядку и возвращает список применённых версий."""
    target_dir = migrations_dir or MIGRATIONS_DIR
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    conn.commit()

    applied_rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
    applied_versions = {row[0] for row in applied_rows}

    newly_applied: list[str] = []
    for sql_file in sorted(target_dir.glob("*.sql")):
        version = sql_file.stem
        if version in applied_versions:
            continue
        logger.info("Применение миграции: %s", version)
        conn.executescript(sql_file.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO schema_migrations (version) VALUES (?)", (version,))
        conn.commit()
        newly_applied.append(version)

    return newly_applied
