from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from flight_monitor.collectors.base import BaseHttpCollector, NetworkError, ParseError
from flight_monitor.collectors.cache import FileCache
from flight_monitor.collectors.opensky import OpenSkyCollector
from flight_monitor.collectors.ourairports import OurAirportsCollector


SAMPLE_AIRPORTS_CSV = """id,ident,type,name,latitude_deg,longitude_deg,elevation_ft,continent,iso_country,iso_region,municipality,scheduled_service,gps_code,iata_code
1,UUEE,large_airport,Sheremetyevo International Airport,55.9726,37.4146,622,EU,RU,RU-MOS,Moscow,yes,UUEE,SVO
2,UUDD,large_airport,Domodedovo International Airport,55.4088,37.9063,588,EU,RU,RU-MOS,Moscow,yes,UUDD,DME
3,EGLL,large_airport,London Heathrow Airport,51.4706,-0.4619,83,EU,GB,GB-ENG,London,yes,EGLL,LHR
4,TEST,heliport,City Helipad,55.75,37.61,400,EU,RU,RU-MOS,Moscow,no,TEST,
"""


def _mock_response(text: str, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.text = text
    resp.status_code = status_code
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


def test_file_cache_set_get_clear(tmp_path: Path) -> None:
    cache = FileCache(tmp_path, ttl_seconds=60)
    assert cache.get("none") is None
    cache.set("k1", {"aircraft": 42})
    assert cache.get("k1") == {"aircraft": 42}
    assert cache.clear() == 1
    assert cache.get("k1") is None


def test_file_cache_ttl_expired(tmp_path: Path) -> None:
    cache = FileCache(tmp_path, ttl_seconds=0)
    cache.set("exp", {"v": 1})
    time.sleep(0.01)
    assert cache.get("exp") is None


def test_retry_after_timeout(tmp_path: Path) -> None:
    session = MagicMock()
    session.headers = {}
    session.get.side_effect = [
        requests.Timeout("timeout"),
        _mock_response(json.dumps({"time": 1700000000, "states": []})),
    ]
    collector = BaseHttpCollector(cache=FileCache(tmp_path), max_retries=3, backoff_factor=0.0, session=session)
    data = collector.fetch_json("https://opensky.test/api")
    assert data["time"] == 1700000000
    assert session.get.call_count == 2


def test_retry_exhausted_raises_network_error(tmp_path: Path) -> None:
    session = MagicMock()
    session.headers = {}
    session.get.side_effect = requests.ConnectionError("offline")
    collector = BaseHttpCollector(cache=FileCache(tmp_path), max_retries=2, backoff_factor=0.0, session=session)
    with pytest.raises(NetworkError):
        collector.fetch_json("https://opensky.test/fail")
    assert session.get.call_count == 2


def test_invalid_json_raises_parse_error(tmp_path: Path) -> None:
    session = MagicMock()
    session.headers = {}
    session.get.return_value = _mock_response("<html>error</html>")
    collector = BaseHttpCollector(cache=FileCache(tmp_path), max_retries=1, backoff_factor=0.0, session=session)
    with pytest.raises(ParseError):
        collector.fetch_json("https://opensky.test/bad")


def test_opensky_fetch_states_and_cache(tmp_path: Path) -> None:
    payload = {
        "time": 1766320000,
        "states": [
            ["abc123", "AFL100  ", "Russian Federation", 1766320000, 1766320000, 37.5, 55.8, 10200.0, False, 230.5],
            ["def456", "KZR201  ", "Kazakhstan", 1766320000, 1766320000, 37.4, 55.9, None, True, 0.0],
        ],
    }
    session = MagicMock()
    session.headers = {}
    session.get.return_value = _mock_response(json.dumps(payload))
    collector = OpenSkyCollector(cache=FileCache(tmp_path, ttl_seconds=300), backoff_factor=0.0, session=session)
    ts1, states1 = collector.fetch_zone_states(54.5, 36.0, 56.8, 39.2)
    ts2, states2 = collector.fetch_zone_states(54.5, 36.0, 56.8, 39.2)
    assert ts1 == ts2
    assert len(states1) == 2
    assert states1[0]["callsign"] == "AFL100"
    assert states1[1]["on_ground"] is True
    assert session.get.call_count == 1  # второй запрос из кэша


def test_opensky_null_states_returns_empty_list(tmp_path: Path) -> None:
    session = MagicMock()
    session.headers = {}
    session.get.return_value = _mock_response(json.dumps({"time": 1766320000, "states": None}))
    collector = OpenSkyCollector(cache=FileCache(tmp_path), backoff_factor=0.0, session=session)
    _, states = collector.fetch_zone_states(40.0, 60.0, 45.0, 65.0)
    assert states == []


def test_opensky_missing_time_raises_parse_error(tmp_path: Path) -> None:
    session = MagicMock()
    session.headers = {}
    session.get.return_value = _mock_response(json.dumps({"states": []}))
    collector = OpenSkyCollector(cache=FileCache(tmp_path), backoff_factor=0.0, session=session)
    with pytest.raises(ParseError):
        collector.fetch_zone_states(54.5, 36.0, 56.8, 39.2)


def test_ourairports_csv_filters_by_bbox_and_type(tmp_path: Path) -> None:
    session = MagicMock()
    session.headers = {}
    session.get.return_value = _mock_response(SAMPLE_AIRPORTS_CSV)
    collector = OurAirportsCollector(cache=FileCache(tmp_path), backoff_factor=0.0, session=session)
    airports = collector.fetch_airports_in_zone("https://example.test/airports.csv", 54.5, 36.0, 56.8, 39.2)
    idents = {a["ident"] for a in airports}
    assert idents == {"UUEE", "UUDD"}  # EGLL вне зоны, TEST это heliport


def test_ourairports_invalid_csv_raises_parse_error() -> None:
    collector = OurAirportsCollector(backoff_factor=0.0)
    with pytest.raises(ParseError):
        collector.parse_airports_csv("col_a,col_b\n1,2\n", 0, 0, 10, 10)
