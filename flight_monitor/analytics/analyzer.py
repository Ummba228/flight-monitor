from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd


@dataclass
class FlightAnalysisReport:
    dynamics: pd.DataFrame
    zone_summary: pd.DataFrame
    outliers: pd.DataFrame
    top_countries: pd.DataFrame


def analyze_flight_data(
    snapshot_rows: list[dict[str, Any]],
    airports_summary_rows: list[dict[str, Any]],
    aircraft_rows: list[dict[str, Any]],
    rolling_window: int = 3,
    iqr_multiplier: float = 1.5,
) -> FlightAnalysisReport:
    """Анализ в pandas: динамика числа самолётов, скользящее среднее, поиск выбросов (IQR), загруженность."""
    if not snapshot_rows:
        empty = pd.DataFrame()
        return FlightAnalysisReport(empty, empty, empty, empty)

    df = pd.DataFrame(snapshot_rows)
    df["captured_at"] = pd.to_datetime(df["captured_at"])
    df = df.sort_values(["zone", "captured_at"]).reset_index(drop=True)

    # 1. Скользящее среднее числа самолётов и индекса загруженности по каждой зоне
    df["aircraft_rolling_mean"] = (
        df.groupby("zone")["aircraft_count"]
        .transform(lambda s: s.rolling(window=rolling_window, min_periods=1).mean())
        .round(2)
    )
    df["load_rolling_mean"] = (
        df.groupby("zone")["load_index"]
        .transform(lambda s: s.rolling(window=rolling_window, min_periods=1).mean())
        .round(2)
    )

    # 2. Поиск выбросов (пиковая / аномальная загруженность методом IQR)
    outlier_frames: list[pd.DataFrame] = []
    for _, grp in df.groupby("zone"):
        q1 = grp["aircraft_count"].quantile(0.25)
        q3 = grp["aircraft_count"].quantile(0.75)
        iqr = q3 - q1
        if iqr == 0:
            continue
        lower = q1 - iqr_multiplier * iqr
        upper = q3 + iqr_multiplier * iqr
        mask = (grp["aircraft_count"] < lower) | (grp["aircraft_count"] > upper)
        found = grp.loc[mask, ["zone", "captured_at", "aircraft_count", "load_index"]].copy()
        if not found.empty:
            found["lower_bound"] = round(float(lower), 2)
            found["upper_bound"] = round(float(upper), 2)
            outlier_frames.append(found)

    outliers = (
        pd.concat(outlier_frames, ignore_index=True)
        if outlier_frames
        else pd.DataFrame(columns=["zone", "captured_at", "aircraft_count", "load_index", "lower_bound", "upper_bound"])
    )

    # 3. Сводка по зонам + объединение с данными аэропортов OurAirports
    zone_summary = (
        df.groupby("zone", as_index=False)
        .agg(
            snapshots_count=("aircraft_count", "count"),
            avg_aircraft=("aircraft_count", "mean"),
            max_aircraft=("aircraft_count", "max"),
            avg_airborne=("airborne_count", "mean"),
            avg_velocity_ms=("avg_velocity_ms", "mean"),
            avg_altitude_m=("avg_altitude_m", "mean"),
            avg_load_index=("load_index", "mean"),
        )
        .round(2)
    )

    if airports_summary_rows:
        ap_df = pd.DataFrame(airports_summary_rows)
        zone_summary = zone_summary.merge(ap_df, on="zone", how="left")
    else:
        zone_summary["total_airports"] = 0
        zone_summary["major_airports"] = 0

    # 4. Топ стран регистрации воздушных судов
    if aircraft_rows:
        ac_df = pd.DataFrame(aircraft_rows)
        top_countries = (
            ac_df[ac_df["origin_country"].fillna("").str.len() > 0]
            .groupby("origin_country", as_index=False)
            .size()
            .rename(columns={"size": "aircraft_records"})
            .sort_values("aircraft_records", ascending=False)
            .head(10)
            .reset_index(drop=True)
        )
    else:
        top_countries = pd.DataFrame(columns=["origin_country", "aircraft_records"])

    return FlightAnalysisReport(
        dynamics=df,
        zone_summary=zone_summary,
        outliers=outliers,
        top_countries=top_countries,
    )
