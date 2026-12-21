from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from flight_monitor.analytics.analyzer import FlightAnalysisReport


def generate_charts(report: FlightAnalysisReport, output_dir: str | Path) -> list[Path]:
    """Строит 3 графика в matplotlib и сохраняет их в output_dir."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []

    # График 1: Динамика числа самолётов + скользящее среднее + выбросы (IQR)
    fig, ax = plt.subplots(figsize=(10, 5))
    if not report.dynamics.empty:
        for zone, grp in report.dynamics.groupby("zone"):
            ax.plot(grp["captured_at"], grp["aircraft_count"], marker="o", alpha=0.55, label=f"{zone} (факт)")
            ax.plot(
                grp["captured_at"],
                grp["aircraft_rolling_mean"],
                linestyle="--",
                linewidth=2,
                label=f"{zone} (скольз. сред.)",
            )
        if not report.outliers.empty:
            ax.scatter(
                report.outliers["captured_at"],
                report.outliers["aircraft_count"],
                color="red",
                zorder=5,
                s=60,
                label="Выбросы трафика (IQR)",
            )
    ax.set_title("Динамика числа самолётов в зонах и скользящее среднее")
    ax.set_xlabel("Время снимка (UTC)")
    ax.set_ylabel("Число самолётов")
    ax.grid(True, linestyle=":", alpha=0.6)
    ax.legend(fontsize=8, ncol=2)
    fig.autofmt_xdate()
    p1 = out / "1_traffic_dynamics.png"
    fig.tight_layout()
    fig.savefig(p1, dpi=150)
    plt.close(fig)
    generated.append(p1)

    # График 2: Загруженность зон (среднее число самолётов vs индекс загруженности на аэропорт)
    fig, ax = plt.subplots(figsize=(9, 5))
    zs = report.zone_summary
    if not zs.empty:
        x = range(len(zs))
        width = 0.35
        ax.bar(
            [i - width / 2 for i in x],
            zs["avg_aircraft"].fillna(0),
            width=width,
            label="Среднее число самолётов",
            color="#2563eb",
        )
        ax.bar(
            [i + width / 2 for i in x],
            zs["avg_load_index"].fillna(0),
            width=width,
            label="Индекс загруженности (бортов / крупный аэропорт)",
            color="#f59e0b",
        )
        ax.set_xticks(list(x))
        ax.set_xticklabels(zs["zone"], rotation=15)
    ax.set_title("Сравнение загруженности воздушных зон (OpenSky + OurAirports)")
    ax.set_ylabel("Показатель")
    ax.grid(axis="y", linestyle=":", alpha=0.6)
    ax.legend()
    p2 = out / "2_zone_load_and_airports.png"
    fig.tight_layout()
    fig.savefig(p2, dpi=150)
    plt.close(fig)
    generated.append(p2)

    # График 3: Топ-10 стран регистрации воздушных судов
    fig, ax = plt.subplots(figsize=(9, 5))
    tc = report.top_countries
    if not tc.empty:
        ax.barh(tc["origin_country"][::-1], tc["aircraft_records"][::-1], color="#10b981")
        ax.set_xlabel("Количество наблюдений бортов")
    ax.set_title("Топ-10 стран регистрации самолётов в отслеживаемых зонах")
    ax.grid(axis="x", linestyle=":", alpha=0.6)
    p3 = out / "3_top_origin_countries.png"
    fig.tight_layout()
    fig.savefig(p3, dpi=150)
    plt.close(fig)
    generated.append(p3)

    return generated
