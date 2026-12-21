from __future__ import annotations

import csv
import io
import logging
from typing import Any

from flight_monitor.collectors.base import BaseHttpCollector, ParseError

logger = logging.getLogger("flight_monitor.collectors.ourairports")

ALLOWED_TYPES = {"large_airport", "medium_airport", "small_airport"}


class OurAirportsCollector(BaseHttpCollector):
    """Загрузчик и парсер CSV-каталога аэропортов OurAirports."""

    def parse_airports_csv(
        self,
        csv_text: str,
        lamin: float,
        lomin: float,
        lamax: float,
        lomax: float,
    ) -> list[dict[str, Any]]:
        reader = csv.DictReader(io.StringIO(csv_text))
        required = {"ident", "type", "name", "latitude_deg", "longitude_deg"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ParseError(
                f"CSV OurAirports не содержит обязательных колонок: {sorted(required)}"
            )

        airports: list[dict[str, Any]] = []
        for row in reader:
            airport_type = (row.get("type") or "").strip()
            if airport_type not in ALLOWED_TYPES:
                continue
            try:
                lat = float(row["latitude_deg"])
                lon = float(row["longitude_deg"])
            except (TypeError, ValueError):
                continue

            if lamin <= lat <= lamax and lomin <= lon <= lomax:
                airports.append(
                    {
                        "ident": (row.get("ident") or "").strip(),
                        "iata_code": (row.get("iata_code") or "").strip(),
                        "name": (row.get("name") or "").strip(),
                        "airport_type": airport_type,
                        "iso_country": (row.get("iso_country") or "").strip(),
                        "municipality": (row.get("municipality") or "").strip(),
                        "latitude": lat,
                        "longitude": lon,
                        "source": "ourairports",
                    }
                )
        return airports

    def fetch_airports_in_zone(
        self,
        csv_url: str,
        lamin: float,
        lomin: float,
        lamax: float,
        lomax: float,
        use_cache: bool = True,
    ) -> list[dict[str, Any]]:
        csv_text = self.fetch_text(csv_url, use_cache=use_cache)
        airports = self.parse_airports_csv(csv_text, lamin, lomin, lamax, lomax)
        logger.info("OurAirports CSV: найдено %d аэропортов в зоне", len(airports))
        return airports
