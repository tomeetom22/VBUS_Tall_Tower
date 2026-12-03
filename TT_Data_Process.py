"""Convert Campbell recordings to headerless, numeric UTESpac CSV files.

Usage: python TT_Data_Process.py [INPUT_FOLDER OUTPUT_FOLDER]
The output folder must already contain a matching <table>_header.csv.
"""

import argparse
import csv
import math
from pathlib import Path
import re
import tempfile

import pandas as pd
from camp2ascii import camp2ascii, headers

headers.MAX_FORMAT = 126

# Default folders for the current PopUp data. Change these when processing
# a different deployment; command-line arguments can also override them.
INPUT_FOLDER = Path('/Users/tomw/Desktop/12_01/TT_Campbell')
# OUTPUT_FOLDER = Path('/Users/tomw/Documents/VBUS/LEMSv3/Data/FleetBlock_Data/PopUp/sitePopUp')
OUTPUT_FOLDER = Path('/Users/tomw/Documents/VBUS/UTESpac-master/siteTallTowerConverted')


# Only remove clear date outliers at a file's edges; larger or interior
# problems stop conversion for review. Ordinary midnight crossings are kept.
MAX_DATE_DEVIATION_DAYS = 2
MAX_BAD_EDGE_SECONDS = 60


def utespac_header(columns, table_name):
    """Translate the known sensor names, preserving column order."""
    result = []
    tall_sonic = {'CSAT1': '2', 'CSAT2': '5', 'CSAT3': '10', 'IRGA': '17.5'}
    popup = table_name.lower().startswith('popup_')
    tall = table_name.lower() == 'fast_20hz'
    irga_names = {
        'IRGA_SONICDIAG': 'sonic_diag_17.5',
        'CO2_DENSITY': 'CO2_17.5', 'H2O_DENSITY': 'H2O_17.5',
        'IRGA_GASDIAG': 'gas_diag_17.5', 'CO2_SIGNAL': 'CO2Sig_17.5',
        'H2O_SIGNAL': 'H2OSig_17.5',
        'CO2_DENSITY_FASTTEMP': 'IRGA_CO2_Density_FastTemp',
    }
    for name in columns:
        name = str(name).strip()
        upper = name.upper()
        match = re.fullmatch(r'CSAT3(B?)_(Ux|Uy|Uz|Ts|Diag)', name, re.I)
        if popup and match:
            height = '2' if match.group(1) else '5'
            component = {'ux': 'Ux', 'uy': 'Uy', 'uz': 'Uz',
                         'ts': 'T_Sonic', 'diag': 'diagnostic'}[match.group(2).lower()]
            name = f'{component}_{height}'
        elif popup and re.fullmatch(r'Ozone_(?:mV|ppbv)', name, re.I):
            name += '_2'
        elif tall and upper in irga_names:
            name = irga_names[upper]
        elif tall and (match := re.fullmatch(r'(CSAT[123]|IRGA)_(Ux|Uy|Uz|Ts)', name, re.I)):
            component = {'ux': 'Ux', 'uy': 'Uy', 'uz': 'Uz', 'ts': 'T_Sonic'}[match.group(2).lower()]
            name = f'{component}_{tall_sonic[match.group(1).upper()]}'
        result.append(name)
    return result


def validate_header(columns, table_name, output_folder):
    header_path = output_folder / f'{table_name}_header.csv'
    if not header_path.is_file():
        raise FileNotFoundError(f'Missing stored header: {header_path}')
    with header_path.open(newline='', encoding='utf-8-sig') as handle:
        stored = next(csv.reader(handle), None)
        if stored is None or any(row for row in csv.reader(handle)):
            raise ValueError(f'Expected a single-line header in {header_path}')
    actual = utespac_header(columns, table_name)
    if actual != stored:
        differences = [f'column {i}: data={a!r}, header={b!r}'
                       for i, (a, b) in enumerate(zip(actual, stored), 1) if a != b]
        if len(actual) != len(stored):
            differences.append(f'column counts: data={len(actual)}, header={len(stored)}')
        raise ValueError(f'Header mismatch for {table_name}: ' + '; '.join(differences[:10]))


def output_name(folder, table_name, timestamp):
    stem = f'{table_name}_{timestamp:%Y_%m_%d_%H%M}'
    candidate = folder / f'{stem}.csv'
    suffix = 2
    while candidate.exists():
        candidate = folder / f'{stem}_{suffix}.csv'
        suffix += 1
    return candidate


def trim_bad_edge_timestamps(frame, timestamps, input_file):
    """Remove short edge runs with invalid or far-outlying dates."""
    if timestamps.dt.tz is not None:
        raise ValueError(f'Timezone-aware timestamps are not supported: {input_file}')
    valid = timestamps.dropna()
    if valid.empty:
        raise ValueError(f'No valid timestamps in {input_file}')
    typical_day = valid.dt.normalize().mode().iloc[0]
    days_from_typical = (timestamps.dt.normalize() - typical_day).dt.days.abs()
    bad = (timestamps.isna() | (days_from_typical > MAX_DATE_DEVIATION_DAYS)).to_numpy()
    if not bad.any():
        return frame, timestamps

    good_indices = (~bad).nonzero()[0]
    if not len(good_indices):
        raise ValueError(f'No timestamps remain in the expected date range: {input_file}')
    start, stop = int(good_indices[0]), int(good_indices[-1]) + 1
    if bad[start:stop].any():
        raise ValueError(f'Invalid or outlying timestamps inside {input_file}; review the recording')

    # A longer span could be a legitimate multi-day file or a larger failure.
    good_times = timestamps.iloc[start:stop]
    intervals = good_times.diff().dt.total_seconds()
    positive_intervals = intervals[intervals > 0]
    if positive_intervals.empty:
        raise ValueError(f'Cannot estimate the sample interval in {input_file}')
    cadence = float(positive_intervals.median())
    max_bad_rows = max(1, math.ceil(MAX_BAD_EDGE_SECONDS / cadence))
    if start > max_bad_rows or len(timestamps) - stop > max_bad_rows:
        raise ValueError(f'Date outliers exceed {MAX_BAD_EDGE_SECONDS} seconds at an edge of {input_file}; review the recording')
    print(f'WARNING: {input_file.name}: removed {start} leading and '
          f'{len(timestamps) - stop} trailing rows with invalid or outlying dates; '
          f'typical date {typical_day.date()}, retained {good_times.iloc[0]} to {good_times.iloc[-1]}.')
    return frame.iloc[start:stop], good_times


def process_campbell_data(input_file, output_folder):
    input_file = Path(input_file)
    output_folder = Path(output_folder)
    table_name = re.sub(r'\d+$', '', input_file.stem).rstrip('_')
    if not table_name:
        raise ValueError(f'Cannot infer table name from {input_file.name}')
    if not output_folder.is_dir():
        raise FileNotFoundError(f'Output folder does not exist: {output_folder}')

    # Read data frames directly, avoiding the intermediate TOA5 writer.
    with tempfile.TemporaryDirectory(prefix='campbell_convert_') as temp_folder:
        converted = camp2ascii(input_file, Path(temp_folder), output_format=4)
        written = []
        for frame in converted:
            validate_header(frame.columns, table_name, output_folder)
            if frame.empty:
                print(f'WARNING: No samples decoded from {input_file}; review the source file if data is expected.')
                continue
            if frame.columns[0] != 'TIMESTAMP':
                raise ValueError(f'Expected TIMESTAMP as first column in {input_file}')
            timestamps = pd.to_datetime(frame.iloc[:, 0], errors='coerce')
            frame, timestamps = trim_bad_edge_timestamps(frame, timestamps, input_file)
            measurements = frame.iloc[:, 1:].replace(r'^\s*$', float('nan'), regex=True)
            measurements = measurements.apply(pd.to_numeric, errors='raise')
            result = pd.DataFrame({
                'year': timestamps.dt.year,
                'day_of_year': timestamps.dt.day_of_year,
                'hhmm': timestamps.dt.hour * 100 + timestamps.dt.minute,
                'seconds': timestamps.dt.second + timestamps.dt.microsecond / 1e6
                           + timestamps.dt.nanosecond / 1e9,
            }, index=frame.index)
            result = pd.concat([result, measurements], axis=1)
            destination = output_name(output_folder, table_name, timestamps.iloc[0])
            # Exclusive creation prevents overwriting an existing recording.
            handle = destination.open('x', newline='', encoding='utf-8')
            try:
                with handle:
                    result.to_csv(handle, index=False, header=False, na_rep='NaN')
            except Exception:
                destination.unlink(missing_ok=True)
                raise
            written.append(destination)
            print(f'Wrote {destination} ({len(result)} rows)')
        return written


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input_folder', type=Path, nargs='?', default=INPUT_FOLDER)
    parser.add_argument('output_folder', type=Path, nargs='?', default=OUTPUT_FOLDER)
    args = parser.parse_args()
    files = sorted(p for p in args.input_folder.iterdir() if p.is_file() and p.suffix.lower() == '.dat')
    if not files:
        parser.error(f'No .dat files found in {args.input_folder}')
    failures = 0
    for input_file in files:
        try:
            print(f'Processing {input_file}')
            process_campbell_data(input_file, args.output_folder)
        except Exception as exc:
            failures += 1
            print(f'ERROR processing {input_file}: {exc}')
    if failures:
        raise SystemExit(f'{failures} file(s) failed; inspect the errors above.')


if __name__ == '__main__':
    main()
