#!/usr/bin/env python3
"""Plot summarized VBUS tall-tower data from converted CSV files.

The converted Campbell files can be large. This program
streams them one row at a time, retaining only one-minute means. It then
plots trailing 30-minute means rather than raw samples.

Input data are read only. PNG files are written to plots.

Example:
    python plot_test_data.py --start 2026-10-16T19:30

``--start`` is UTC, matching the converted CR3000 timestamps and plot axes.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import tempfile
from collections import deque
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np


MISSING_VALUES = (-7999.0, -9999.0)
ROLLING_WINDOW = timedelta(minutes=30)
MIN_OZONE_PPBV = 0.0
MAX_OZONE_PPBV = 500.0
OZONE_PPBV_PER_MV = 0.1
# October 16, 2026 zeroing means from Ozone_Calibration/plot_ozone_zeroing.py.
# Ozone 1 is the 2 m/bottom sensor; Ozone 2 is the top sensor.
OZONE1_MV_OFFSET = 112.30
OZONE2_MV_OFFSET = 0 # Just used test value for now as it is broken
SITE_LATITUDE_DEG = 40.7507
SITE_LONGITUDE_DEG = -111.9014
MOUNTAIN_TIME = ZoneInfo("America/Denver")
SYNOPTIC_TIMESERIES_URL = "https://api.synopticdata.com/v2/stations/timeseries"
DEFAULT_HAWTHORNE_CACHE = Path(__file__).resolve().parent / "hawthorne_ozone.csv"
DEFAULT_HAWTHORNE_FILE = Path(__file__).resolve().parent / "QHW.2026-11-16.csv"

RAW_COLUMN_LABELS = {
    "Fast": [
        "CSAT1_Ux (m/s)", "CSAT1_Uy (m/s)", "CSAT1_Uz (m/s)", "CSAT1_Ts (deg C)",
        "CSAT2_Ux (m/s)", "CSAT2_Uy (m/s)", "CSAT2_Uz (m/s)", "CSAT2_Ts (deg C)",
        "CSAT3_Ux (m/s)", "CSAT3_Uy (m/s)", "CSAT3_Uz (m/s)", "CSAT3_Ts (deg C)",
        "IRGA_Ux (m/s)", "IRGA_Uy (m/s)", "IRGA_Uz (m/s)", "IRGA_Ts (deg C)",
        "IRGA_SonicDiag", "CO2_Density (mg/m^3)", "H2O_Density (g/m^3)",
        "IRGA_GasDiag", "IRGA_AirTemp (deg C)", "IRGA_AirPressure (kPa)",
        "CO2_Signal", "H2O_Signal", "CO2_Density_FastTemp (mg/m^3)",
        "BattVolt (V)", "LoggerTemp (deg C)",
    ],
    "CNR4": [
        "SW_Up_mV", "SW_Down_mV", "LW_Up_mV", "LW_Down_mV",
        "SW_Up (W/m^2)", "SW_Down (W/m^2)", "LW_Up (W/m^2)",
        "LW_Down (W/m^2)", "CNR4_T_C (deg C)", "SW_Net (W/m^2)",
        "LW_Net (W/m^2)", "NetRadiation (W/m^2)", "Albedo",
    ],
    "Ozone": ["Ozone1_mV", "Ozone2_mV", "Ozone1 (ppbv)", "Ozone2 (ppbv)"],
}

# Some UTESpac header files use measurement heights instead of sensor names.
FAST_ALIASES = dict(zip(
    [label.split(" (", 1)[0] for label in RAW_COLUMN_LABELS["Fast"]],
    [f"{component}_{height}" for height in (2, 5, 10, 17.5)
     for component in ("Ux", "Uy", "Uz", "T_Sonic")]
    + ["sonic_diag_17.5", "CO2_17.5", "H2O_17.5", "gas_diag_17.5",
       "IRGA_AirTemp", "IRGA_AirPressure", "CO2Sig_17.5", "H2OSig_17.5",
       "IRGA_CO2_Density_FastTemp", "BattVolt", "LoggerTemp"],
))
HEADER_FILES = {
    "Fast": "Fast_20Hz_header.csv",
    "CNR4": "CNR4_0p1Hz_header.csv",
    "Ozone": "Ozone_0p5Hz_header.csv",
}


def iter_csv_rows(path: Path, sensor_name: str):
    """Yield timestamps and measurements from a converted Campbell CSV."""
    columns = [label.split(" (", 1)[0] for label in RAW_COLUMN_LABELS[sensor_name]]
    if sensor_name == "Ozone":
        columns = ["Ozone1_mV", "Ozone2_mV", "Ozone1", "Ozone2"]
    with path.open(newline="") as data_file:
        first_row = next(csv.reader(data_file), [])
        data_file.seek(0)
        if first_row and first_row[0].strip().lstrip("\ufeff") == "TIMESTAMP":
            reader = csv.DictReader(data_file)
            first_data_line = 2
        else:
            header_path = path.parent / HEADER_FILES[sensor_name]
            with header_path.open(newline="") as header_file:
                header = next(csv.reader(header_file))
            header[0] = header[0].lstrip("\ufeff")
            def converted_rows():
                for fields in csv.reader(data_file):
                    if len(fields) == len(header) + 3:
                        try:
                            year, day, hhmm = map(int, fields[:3])
                            seconds = float(fields[3])
                            if not (1 <= day <= (366 if date(year, 12, 31).timetuple().tm_yday == 366 else 365)
                                    and 0 <= hhmm // 100 < 24 and 0 <= hhmm % 100 < 60
                                    and 0 <= seconds < 60):
                                raise ValueError("timestamp component out of range")
                            timestamp = datetime(year, 1, 1) + timedelta(
                                days=day - 1, hours=hhmm // 100,
                                minutes=hhmm % 100, seconds=seconds,
                            )
                        except ValueError as exc:
                            raise ValueError(f"Invalid timestamp in {path}: {fields[:4]}") from exc
                        fields = [timestamp.isoformat(), *fields[4:]]
                    yield dict(zip(header, fields))
            reader = converted_rows()
            first_data_line = 1
        available = set(reader.fieldnames or []) if first_data_line == 2 else set(header)
        columns = [name if name in available else FAST_ALIASES.get(name, name)
                   for name in columns] if sensor_name == "Fast" else columns
        missing = set(["TIMESTAMP", *columns]) - available
        if missing:
            raise ValueError(f"Missing columns in {path}: {', '.join(sorted(missing))}")
        for line_number, row in enumerate(reader, start=first_data_line):
            try:
                timestamp = datetime.fromisoformat(row["TIMESTAMP"].replace("Z", "+00:00"))
                if timestamp.tzinfo is not None:
                    timestamp = timestamp.astimezone(timezone.utc).replace(tzinfo=None)
                values = np.asarray([float(row[col]) if row[col].strip() else np.nan for col in columns])
            except (ValueError, KeyError, AttributeError) as exc:
                raise ValueError(f"Could not parse {path}:{line_number}") from exc

            values[np.isin(values, MISSING_VALUES)] = np.nan
            if sensor_name == "Fast":
                if values[17] <= 0:
                    values[17] = np.nan
                if values[18] >= 100:
                    values[18] = np.nan
            yield timestamp, values


def parse_utc_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 start time and normalize it to a naive UTC value."""
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "expected ISO-8601 UTC time, e.g. 2026-10-16T19:30 or 2026-10-16T19:30Z"
        ) from exc
    if timestamp.tzinfo is not None:
        timestamp = timestamp.astimezone(timezone.utc).replace(tzinfo=None)
    return timestamp


def select_files_for_start(files: list[Path], start: datetime | None, sensor_name: str) -> list[Path]:
    """Keep daily files that could contain data at or after the UTC start.

    Early files may begin at times other than midnight, so allow a full day
    after each file's first record instead of comparing calendar dates.
    """
    if start is None:
        return files
    selected = []
    for path in files:
        first_row = next(iter_csv_rows(path, sensor_name), None)
        if first_row is None:
            print(f"Skipping empty file: {path}", flush=True)
        elif first_row[0] + timedelta(days=1) >= start:
            selected.append(path)
    return selected


def expand_bin_width(
    totals: np.ndarray, counts: np.ndarray, width: int
) -> tuple[np.ndarray, np.ndarray]:
    """Pad a minute-bin accumulator if a later file has more columns."""
    if width <= len(totals):
        return totals, counts
    return (
        np.pad(totals, (0, width - len(totals)), constant_values=0.0),
        np.pad(counts, (0, width - len(counts)), constant_values=0),
    )


def aggregate_to_minutes(
    files: list[Path], sensor_name: str, start: datetime | None = None
) -> tuple[list[datetime], np.ndarray]:
    """Stream files and return one-minute means, without retaining raw rows."""
    minute_bins: dict[datetime, tuple[np.ndarray, np.ndarray]] = {}

    for path in files:
        for timestamp, values in iter_csv_rows(path, sensor_name):
            if start is not None and timestamp < start:
                continue
            minute = timestamp.replace(second=0, microsecond=0)
            if minute not in minute_bins:
                totals = np.zeros(len(values), dtype=float)
                counts = np.zeros(len(values), dtype=np.int64)
            else:
                totals, counts = minute_bins[minute]
                totals, counts = expand_bin_width(totals, counts, len(values))

            valid = np.isfinite(values)
            totals[: len(values)][valid] += values[valid]
            counts[: len(values)][valid] += 1
            minute_bins[minute] = totals, counts

    if not minute_bins:
        return [], np.empty((0, 0))

    timestamps = sorted(minute_bins)
    width = max(len(minute_bins[timestamp][0]) for timestamp in timestamps)
    data = np.full((len(timestamps), width), np.nan)
    for row_index, timestamp in enumerate(timestamps):
        totals, counts = minute_bins[timestamp]
        valid = counts > 0
        data[row_index, : len(totals)][valid] = totals[valid] / counts[valid]
    return timestamps, data


def rolling_mean(
    timestamps: list[datetime], data: np.ndarray, window: timedelta
) -> np.ndarray:
    """Calculate trailing time-based means, ignoring missing values."""
    sums = np.zeros(data.shape[1], dtype=float)
    counts = np.zeros(data.shape[1], dtype=np.int64)
    active: deque[tuple[datetime, np.ndarray]] = deque()
    means = np.full(data.shape, np.nan)

    for row_index, (timestamp, values) in enumerate(zip(timestamps, data)):
        active.append((timestamp, values))
        valid = np.isfinite(values)
        sums[valid] += values[valid]
        counts[valid] += 1

        cutoff = timestamp - window
        while active and active[0][0] <= cutoff:
            _, expired = active.popleft()
            valid = np.isfinite(expired)
            sums[valid] -= expired[valid]
            counts[valid] -= 1

        valid = counts > 0
        means[row_index, valid] = sums[valid] / counts[valid]

    return means


def load_hawthorne_ozone(
    start: datetime, end: datetime, token: str | None
) -> tuple[list[datetime], np.ndarray]:
    """Fetch QHW ozone observations overlapping the tower's UTC time span."""
    if not token:
        print("Set SYNOPTIC_TOKEN to load Hawthorne ozone from the API.", flush=True)
        return [], np.array([], dtype=float)
    params = {
        "stid": "QHW", "vars": "ozone_concentration", "token": token,
        "start": start.strftime("%Y%m%d%H%M"),
        "end": (end + timedelta(minutes=1)).strftime("%Y%m%d%H%M"),
        "obtimezone": "UTC",
    }
    try:
        with urlopen(f"{SYNOPTIC_TIMESERIES_URL}?{urlencode(params)}", timeout=30) as response:
            payload = json.load(response)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        print("Could not retrieve Hawthorne ozone from Synoptic.", flush=True)
        return [], np.array([], dtype=float)
    summary = payload.get("SUMMARY", {})
    if summary.get("RESPONSE_CODE") != 1:
        print("Synoptic returned no Hawthorne data or rejected the request; check the token and date range.", flush=True)
        return [], np.array([], dtype=float)
    units = str(payload.get("UNITS", {}).get("ozone_concentration", "")).lower().strip()
    if units in ("ppb", "ppbv"):
        factor = 1.0
    elif units in ("ppm", "ppmv"):
        factor = 1000.0
    else:
        print(f"Unrecognized Synoptic ozone units: {units!r}; skipping comparison.", flush=True)
        return [], np.array([], dtype=float)
    timestamps: list[datetime] = []
    ozone_ppbv: list[float] = []
    for station in payload.get("STATION", []):
        observations = station.get("OBSERVATIONS", {})
        keys = sorted(k for k in observations if k.startswith("ozone_concentration_set_"))
        for index, time_string in enumerate(observations.get("date_time", [])):
            try:
                timestamp = datetime.fromisoformat(time_string.replace("Z", "+00:00"))
                if timestamp.tzinfo is not None:
                    timestamp = timestamp.astimezone(timezone.utc).replace(tzinfo=None)
            except (AttributeError, TypeError, ValueError):
                continue
            ozone = None
            for key in keys:
                try:
                    candidate = float(observations[key][index]) * factor
                except (IndexError, TypeError, ValueError):
                    continue
                if np.isfinite(candidate):
                    ozone = candidate
                    break
            if ozone is None:
                continue
            if start <= timestamp <= end:
                timestamps.append(timestamp)
                ozone_ppbv.append(ozone)

    return timestamps, np.asarray(ozone_ppbv, dtype=float)


def read_hawthorne_download(path: Path) -> dict[datetime, float]:
    """Read ozone in ppb from a downloaded Synoptic QHW CSV."""
    if not path.is_file():
        return {}
    observations = {}
    with path.open(newline="", encoding="utf-8-sig") as data_file:
        rows = csv.DictReader(line for line in data_file if not line.startswith("#"))
        for row in rows:
            try:
                timestamp = datetime.fromisoformat(row["Date_Time"].replace("Z", "+00:00"))
                if timestamp.tzinfo is not None:
                    timestamp = timestamp.astimezone(timezone.utc).replace(tzinfo=None)
            except (KeyError, TypeError, ValueError):
                continue
            for column in ("ozone_concentration_set_1", "ozone_concentration_set_2"):
                try:
                    value = float(row[column])
                except (KeyError, TypeError, ValueError):
                    continue
                if np.isfinite(value):
                    observations[timestamp] = value
                    break
    return observations


def read_hawthorne_cache(path: Path) -> dict[datetime, float]:
    """Read saved UTC ozone observations in ppbv."""
    if not path.is_file():
        return {}
    observations = {}
    with path.open(newline="", encoding="utf-8") as data_file:
        for row in csv.DictReader(data_file):
            try:
                timestamp = datetime.fromisoformat(row["timestamp_utc"].replace("Z", "+00:00"))
                if timestamp.tzinfo is not None:
                    timestamp = timestamp.astimezone(timezone.utc).replace(tzinfo=None)
                value = float(row["ozone_ppbv"])
            except (KeyError, TypeError, ValueError):
                continue
            if np.isfinite(value):
                observations[timestamp] = value
    return observations


def save_hawthorne_cache(path: Path, observations: dict[datetime, float]) -> None:
    """Atomically save all cached ozone observations in timestamp order."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", newline="", encoding="utf-8", dir=path.parent, delete=False
        ) as data_file:
            temporary_path = Path(data_file.name)
            writer = csv.writer(data_file)
            writer.writerow(["timestamp_utc", "ozone_ppbv"])
            writer.writerows(
                (timestamp.isoformat() + "Z", value)
                for timestamp, value in sorted(observations.items())
            )
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def limit_ozone_ppbv(data: np.ndarray) -> np.ndarray:
    """Constrain valid ozone channels to the physically useful 0–500 ppbv range."""
    if data.shape[1] <= 2:
        return data
    bounded = data.copy()
    final_column = min(4, bounded.shape[1])
    bounded[:, 2:final_column] = np.clip(
        bounded[:, 2:final_column], MIN_OZONE_PPBV, MAX_OZONE_PPBV
    )
    return bounded


def add_ozone_calibration(data: np.ndarray) -> np.ndarray:
    """Recalculate ozone ppbv from mV channels and October 16 zero offsets.

    The converted files include logger-calculated ppbv columns, but plotting
    deliberately ignores them so every ozone plot uses the same offsets.
    """
    if data.shape[1] < 4:
        return data
    calibrated = data.copy()
    calibrated[:, 2] = (calibrated[:, 0] - OZONE1_MV_OFFSET) * OZONE_PPBV_PER_MV
    calibrated[:, 3] = (calibrated[:, 1] - OZONE2_MV_OFFSET) * OZONE_PPBV_PER_MV
    return calibrated


def labels_for(sensor_name: str, column_count: int) -> list[str]:
    labels = RAW_COLUMN_LABELS[sensor_name]
    return labels[:column_count] + [
        f"Column {index + 1}" for index in range(len(labels), column_count)
    ]


def sunrise_sunset_utc(local_day: date) -> tuple[datetime, datetime]:
    """Return NOAA-approximate sunrise and sunset as naive UTC datetimes."""
    day_number = local_day.timetuple().tm_yday
    gamma = 2.0 * math.pi / 365.0 * (day_number - 1)
    equation_of_time = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )
    solar_declination = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
        - 0.002697 * math.cos(3.0 * gamma)
        + 0.00148 * math.sin(3.0 * gamma)
    )
    latitude = math.radians(SITE_LATITUDE_DEG)
    zenith = math.radians(90.833)
    hour_angle = math.acos(
        max(
            -1.0,
            min(
                1.0,
                math.cos(zenith) / (math.cos(latitude) * math.cos(solar_declination))
                - math.tan(latitude) * math.tan(solar_declination),
            ),
        )
    )
    solar_noon_minutes = 720.0 - 4.0 * SITE_LONGITUDE_DEG - equation_of_time
    offset_minutes = 4.0 * math.degrees(hour_angle)
    midnight_utc = datetime.combine(local_day, time.min, tzinfo=timezone.utc)
    sunrise = midnight_utc + timedelta(minutes=solar_noon_minutes - offset_minutes)
    sunset = midnight_utc + timedelta(minutes=solar_noon_minutes + offset_minutes)
    return sunrise.replace(tzinfo=None), sunset.replace(tzinfo=None)


def add_night_shading(axis: plt.Axes, timestamps: list[datetime]) -> None:
    """Shade nighttime using site sunrise/sunset, while retaining UTC x-axes."""
    if not timestamps:
        return
    start_local = timestamps[0].replace(tzinfo=timezone.utc).astimezone(MOUNTAIN_TIME).date()
    end_local = timestamps[-1].replace(tzinfo=timezone.utc).astimezone(MOUNTAIN_TIME).date()
    local_day = start_local - timedelta(days=2)
    final_day = end_local + timedelta(days=1)
    label_added = False
    while local_day <= final_day:
        _, sunset = sunrise_sunset_utc(local_day)
        next_sunrise, _ = sunrise_sunset_utc(local_day + timedelta(days=1))
        axis.axvspan(
            sunset,
            next_sunrise,
            color="#405a73",
            alpha=0.12,
            linewidth=0,
            label="Night (America/Denver)" if not label_added else None,
            zorder=0,
        )
        label_added = True
        local_day += timedelta(days=1)


def format_axes(axis: plt.Axes, timestamps: list[datetime]) -> None:
    add_night_shading(axis, timestamps)
    axis.grid(True, alpha=0.3)
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d\n%H:%M"))
    axis.set_xlabel("UTC time (night shading uses America/Denver)")
    if len(timestamps) > 1:
        axis.set_xlim(timestamps[0], timestamps[-1])


def plot_cnr4_rolling_means(
    timestamps: list[datetime], rolling_data: np.ndarray, output_directory: Path
) -> None:
    """Save 30-minute means for every CNR4 radiation component and albedo."""
    component_groups = {
        "Shortwave radiation (W/m²)": [4, 5],  # SW up, SW down
        "Longwave radiation (W/m²)": [6, 7],  # LW up, LW down
        "Net radiation (W/m²)": [9, 10, 11],  # SW net, LW net, total net
        "Albedo": [12],
    }
    component_groups = {
        group_label: [
            column_index
            for column_index in column_indices
            if column_index < rolling_data.shape[1]
        ]
        for group_label, column_indices in component_groups.items()
    }
    component_groups = {
        group_label: column_indices
        for group_label, column_indices in component_groups.items()
        if column_indices
    }
    figure, axes = plt.subplots(
        len(component_groups),
        1,
        sharex=True,
        figsize=(14, max(4, 2.75 * len(component_groups))),
        squeeze=False,
    )
    labels = labels_for("CNR4", rolling_data.shape[1])
    for axis, (group_label, column_indices) in zip(axes[:, 0], component_groups.items()):
        for column_index in column_indices:
            axis.plot(
                timestamps,
                rolling_data[:, column_index],
                linewidth=0.8,
                label=labels[column_index],
            )
        axis.set_ylabel(group_label)
        axis.legend(loc="upper right", fontsize="small")
        format_axes(axis, timestamps)

    figure.suptitle("CNR4: trailing 30-minute rolling means")
    figure.tight_layout()
    figure.savefig(
        output_directory / "cnr4_30min_rolling_mean.png",
        dpi=150,
        bbox_inches="tight",
    )
    plt.close(figure)


def plot_fast_sonic_rolling_means(
    timestamps: list[datetime], rolling_data: np.ndarray, output_directory: Path
) -> None:
    """Overlay matching sonic variables; diagnostic fields are intentionally omitted."""
    groups = {
        "Ux (m/s)": [0, 4, 8, 12],
        "Uy (m/s)": [1, 5, 9, 13],
        "Uz (m/s)": [2, 6, 10, 14],
        "Ts (deg C)": [3, 7, 11, 15],
    }
    sensor_names = ["CSAT1", "CSAT2", "CSAT3", "IRGA"]
    figure, axes = plt.subplots(4, 1, sharex=True, figsize=(14, 12), squeeze=False)
    for axis, (label, indices) in zip(axes[:, 0], groups.items()):
        for sensor_name, column_index in zip(sensor_names, indices):
            if column_index < rolling_data.shape[1]:
                axis.plot(timestamps, rolling_data[:, column_index], linewidth=0.8, label=sensor_name)
        axis.set_ylabel(label)
        format_axes(axis, timestamps)
        axis.legend(loc="upper right", ncols=2, fontsize="small")

    figure.suptitle("Sonic and IRGASON: trailing 30-minute rolling means")
    figure.tight_layout()
    figure.savefig(
        output_directory / "fast_sonics_30min_rolling_mean.png",
        dpi=150,
        bbox_inches="tight",
    )
    plt.close(figure)


def plot_fast_co2_h2o_rolling_means(
    timestamps: list[datetime], rolling_data: np.ndarray, output_directory: Path
) -> None:
    """Plot CO2 and H2O density rolling means."""
    columns = [17, 18]
    labels = labels_for("Fast", rolling_data.shape[1])
    columns = [column for column in columns if column < rolling_data.shape[1]]
    figure, axes = plt.subplots(2, 1, sharex=True, figsize=(14, 7), squeeze=False)
    for axis, column_index in zip(axes[:, 0], columns):
        axis.plot(timestamps, rolling_data[:, column_index], linewidth=0.8)
        axis.set_ylabel(labels[column_index])
        format_axes(axis, timestamps)

    figure.suptitle("CO2 and H2O densities: trailing 30-minute rolling means")
    figure.tight_layout()
    figure.savefig(
        output_directory / "fast_co2_h2o_density_30min_rolling_mean.png",
        dpi=150,
        bbox_inches="tight",
    )
    plt.close(figure)


def plot_ozone_rolling_means(
    timestamps: list[datetime],
    rolling_data: np.ndarray,
    output_directory: Path,
    deq_timestamps: list[datetime],
    deq_ozone_ppbv: np.ndarray,
) -> None:
    """Compare CR3000 ozone against Utah DEQ Hawthorne hourly ozone."""
    figure, axis = plt.subplots(figsize=(14, 5))
    for column_index, label in ((2, "Ozone1 (ppbv)"), (3, "Ozone2 (ppbv)")):
        if column_index < rolling_data.shape[1]:
            axis.plot(timestamps, rolling_data[:, column_index], linewidth=0.9, label=label)
    if deq_timestamps:
        axis.plot(
            deq_timestamps,
            deq_ozone_ppbv,
            color="black",
            linestyle="none",
            marker="o",
            markersize=3.5,
            label="Utah DEQ Hawthorne (hourly)",
        )
    else:
        print(
            "No Utah DEQ Hawthorne ozone records overlap the CR3000 ozone time span.",
            flush=True,
        )
    format_axes(axis, timestamps)
    axis.set_ylabel("Ozone (ppbv)")
    axis.legend(loc="upper right")
    figure.suptitle("Ozone: CR3000 trailing 30-minute means and Hawthorne hourly data")
    figure.tight_layout()
    figure.savefig(
        output_directory / "ozone_30min_rolling_mean.png",
        dpi=150,
        bbox_inches="tight",
    )
    plt.close(figure)


def plot_irga_wind_rose(minute_data: np.ndarray, output_directory: Path) -> None:
    """Plot a meteorological wind-from rose from the top IRGASON.

    The sonic is oriented with +Ux toward true west (270 degrees). With the
    right-handed sonic coordinate system and +Uz upward, +Uy points south.
    The resulting direction is converted from velocity-toward to the usual
    meteorological wind-from convention.
    """
    if minute_data.shape[1] < 14:
        return

    u_component = minute_data[:, 12]
    v_component = minute_data[:, 13]
    speed_all = np.hypot(u_component, v_component)
    finite_speed = np.isfinite(speed_all)
    valid = finite_speed & (speed_all >= 0.1)
    if not np.any(valid):
        return

    # +Ux is west and +Uy is south: 90 - atan2(v, u) is the wind-from azimuth.
    direction_from = (90.0 - np.degrees(np.arctan2(v_component[valid], u_component[valid]))) % 360.0
    speed = speed_all[valid]
    sector_count = 16
    sector_width = 360.0 / sector_count
    sector_index = (np.floor((direction_from + sector_width / 2.0) / sector_width).astype(int)
                    % sector_count)
    speed_edges = np.array([0.1, 1.0, 3.0, 5.0, 8.0, np.inf])
    speed_labels = ["0.1–1", "1–3", "3–5", "5–8", "≥8 m/s"]
    colors = plt.cm.viridis(np.linspace(0.18, 0.88, len(speed_labels)))
    total_records = np.count_nonzero(finite_speed)

    figure, axis = plt.subplots(figsize=(9, 9), subplot_kw={"projection": "polar"})
    angles = np.deg2rad(np.arange(sector_count) * sector_width)
    bottoms = np.zeros(sector_count)
    for lower, upper, label, color in zip(
        speed_edges[:-1], speed_edges[1:], speed_labels, colors
    ):
        values = np.zeros(sector_count)
        in_speed_bin = (speed >= lower) & (speed < upper)
        for sector in range(sector_count):
            values[sector] = np.count_nonzero(in_speed_bin & (sector_index == sector))
        values = 100.0 * values / total_records
        axis.bar(
            angles,
            values,
            width=np.deg2rad(sector_width * 0.9),
            bottom=bottoms,
            color=color,
            edgecolor="white",
            linewidth=0.5,
            align="center",
            label=label,
        )
        bottoms += values

    calm_percent = 100.0 * np.count_nonzero(finite_speed & (speed_all < 0.1)) / total_records
    axis.set_theta_zero_location("N")
    axis.set_theta_direction(-1)
    axis.set_thetagrids(np.arange(0, 360, 45), labels=["N", "NE", "E", "SE", "S", "SW", "W", "NW"])
    axis.set_ylabel("Occurrence (%)", labelpad=28)
    axis.set_title(
        "Top IRGASON wind rose: one-minute mean wind-from direction\n"
        f"Calm (<0.1 m/s): {calm_percent:.1f}%",
        va="bottom",
    )
    axis.legend(title="Wind speed", loc="lower left", bbox_to_anchor=(1.05, 0.0))
    figure.tight_layout()
    figure.savefig(output_directory / "irga_wind_rose.png", dpi=150, bbox_inches="tight")
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "data_directory",
        nargs="?",
        type=Path,
        default="/Users/tomw/Documents/VBUS/UTESpac-master/siteTallTowerConverted",
        help="directory containing converted CSV files",
    )
    parser.add_argument(
        "--output-directory",
        type=Path,
        default=Path(__file__).parent / "plots",
        help="directory for PNG output (default: plots)",
    )
    parser.add_argument(
        "--start",
        type=parse_utc_timestamp,
        help="include records at or after this ISO-8601 UTC timestamp",
    )
    parser.add_argument(
        "--skip-fast",
        action="store_true",
        help="skip the high-volume 20 Hz Fast table",
    )
    parser.add_argument(
        "--pull-data", action="store_true",
        help="fetch Hawthorne ozone from Synoptic and update the local cache",
    )
    parser.add_argument(
        "--hawthorne-cache", type=Path, default=DEFAULT_HAWTHORNE_CACHE,
        help="saved Hawthorne ozone CSV (default: hawthorne_ozone.csv beside this script)",
    )
    parser.add_argument(
        "--hawthorne-file", type=Path, default=DEFAULT_HAWTHORNE_FILE,
        help="downloaded Synoptic QHW CSV (default: QHW.2026-11-16.csv beside this script)",
    )
    args = parser.parse_args()

    families = {
        "Fast": "Fast_20Hz_*.csv",
        "CNR4": "CNR4_0p1Hz_*.csv",
        "Ozone": "Ozone_0p5Hz_*.csv",
    }
    files_by_family = {
        name: sorted(path for path in args.data_directory.glob(pattern)
                     if not path.stem.lower().rstrip().endswith("header"))
        for name, pattern in families.items()
    }
    if args.skip_fast:
        files_by_family["Fast"] = []
    if not any(files_by_family.values()):
        parser.error(f"No expected CSV files found in {args.data_directory}")

    if args.start is not None:
        for name, files in files_by_family.items():
            selected = select_files_for_start(files, args.start, name)
            print(f"{name}: selected {len(selected)} of {len(files)} files for start time.", flush=True)
            files_by_family[name] = selected
        if not any(files_by_family.values()):
            parser.error(f"No daily files can contain data at or after {args.start} UTC")

    args.output_directory.mkdir(parents=True, exist_ok=True)
    for sensor_name, files in files_by_family.items():
        if not files:
            continue
        print(f"Processing {sensor_name} ({len(files)} files)...", flush=True)
        timestamps, minute_data = aggregate_to_minutes(files, sensor_name, args.start)
        if not timestamps:
            print(f"No {sensor_name} records at or after the start time.", flush=True)
            continue
        if sensor_name == "Ozone":
            minute_data = add_ozone_calibration(minute_data)
            minute_data = limit_ozone_ppbv(minute_data)
        if sensor_name == "CNR4" and minute_data.shape[1] > 12:
            valid_albedo = (minute_data[:, 12] > 0.0) & (minute_data[:, 12] <= 1.0)
            minute_data[~valid_albedo, 12] = np.nan
        rolling_data = rolling_mean(timestamps, minute_data, ROLLING_WINDOW)
        if sensor_name == "Fast":
            plot_fast_sonic_rolling_means(timestamps, rolling_data, args.output_directory)
            plot_fast_co2_h2o_rolling_means(timestamps, rolling_data, args.output_directory)
            plot_irga_wind_rose(minute_data, args.output_directory)
        elif sensor_name == "CNR4":
            if minute_data.shape[1] > 12:
                rolling_data[~valid_albedo, 12] = np.nan
            plot_cnr4_rolling_means(timestamps, rolling_data, args.output_directory)
        elif sensor_name == "Ozone":
            cached = read_hawthorne_download(args.hawthorne_file)
            cached.update(read_hawthorne_cache(args.hawthorne_cache))
            print(f"Loaded {len(cached)} saved Hawthorne ozone observations.", flush=True)
            if args.pull_data:
                print("Loading Hawthorne ozone from Synoptic...", flush=True)
                pulled_times, pulled_values = load_hawthorne_ozone(
                    timestamps[0], timestamps[-1], os.environ.get("SYNOPTIC_TOKEN")
                )
                if pulled_times:
                    cached.update(zip(pulled_times, pulled_values))
                    save_hawthorne_cache(args.hawthorne_cache, cached)
                    print(f"Saved {len(cached)} Hawthorne observations to {args.hawthorne_cache}.", flush=True)
            if not cached:
                print("No saved Hawthorne ozone; use --pull-data with SYNOPTIC_TOKEN to fetch it.", flush=True)
            selected = sorted((t, v) for t, v in cached.items() if timestamps[0] <= t <= timestamps[-1])
            deq_timestamps = [t for t, _ in selected]
            deq_ozone_ppbv = np.asarray([v for _, v in selected], dtype=float)
            plot_ozone_rolling_means(
                timestamps,
                rolling_data,
                args.output_directory,
                deq_timestamps,
                deq_ozone_ppbv,
            )
        print(f"Wrote {sensor_name} plots from {len(timestamps)} one-minute records.", flush=True)


if __name__ == "__main__":
    main()
