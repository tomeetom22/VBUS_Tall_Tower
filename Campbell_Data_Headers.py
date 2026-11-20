"""Separate a converted Campbell CSV's first-line header from its data."""

import csv
from datetime import datetime, timedelta
import io
from pathlib import Path
import re


def popup_header(columns):
    """Add pop-up sensor heights and UTESpac sonic template names."""
    result = []
    for column in columns:
        match = re.fullmatch(r"CSAT3(B?)_(Ux|Uy|Uz|Ts|Diag)", column, re.IGNORECASE)
        if match:
            height = 2 if match.group(1) else 5
            component = match.group(2).lower()
            name = {"ux": "Ux", "uy": "Uy", "uz": "Uz",
                    "ts": "T_Sonic", "diag": "diagnostic"}[component]
            column = f"{name}_{height}"
        elif re.fullmatch(r"Ozone_(?:mV|ppbv)", column, re.IGNORECASE):
            column = f"{column}_2"
        result.append(column)
    return result


def remove_headers(input_file, output_folder, *, recording_type=None):
    """Strip input_file in place and save its header CSV in output_folder.

    output_folder is used only for <recording_type>_header.csv files.
    Shift the data in bounded chunks without making a full-size temporary copy.
    An interruption during this in-place rewrite can leave the data incomplete.
    Save the header without overwriting an existing header.
    Raise ValueError if the existing header differs, before changing any data.

    Infer recording type by removing the date suffix and recording number:
    PopUp_CSAT_20Hz_2026-11-16.csv -> PopUp_CSAT_20Hz_header.csv
    CSV_Fast_20Hz3_2026_08_21_2019.dat -> CSV_Fast_20Hz_header.csv
    Pass recording_type explicitly for other naming conventions.

    Expects a single header line as written by TT_Data_Process.py, not a raw
    four-line TOA5 header. Copies all remaining bytes, including duplicate rows.
    PopUp recording headers receive sensor heights and sonic template names.
    Rename the input using the first sample's date and time. Returns the new
    data path and header path. This does not convert data columns to UTESpac format.
    """
    input_path = Path(input_file)
    data_path = input_path
    if recording_type is None:
        recording_type = re.split(r"_\d{4}[-_]\d{2}[-_]\d{2}(?:_|$)", input_path.stem)[0]
        recording_type = re.sub(r"\d+$", "", recording_type).rstrip("_")
    if not recording_type or Path(recording_type).name != recording_type:
        raise ValueError("recording_type must be a nonempty filename component")
    header_path = Path(output_folder) / f"{recording_type}_header.csv"
    if header_path.resolve() in {input_path.resolve(), data_path.resolve()}:
        raise ValueError("The header file must be separate from the data file")

    with input_path.open("r+b") as source:
        header = source.readline()
        if not header.strip():
            raise ValueError(f"Empty file or blank header: {input_path}")
        columns = next(csv.reader([header.decode("utf-8-sig")]))
        first_column = columns[0].strip()
        if first_column == "TOA5":
            raise ValueError("Convert the four-line TOA5 header to a single CSV header first")
        # Avoid deleting a measurement if a stripped file is processed again.
        try:
            float(first_column)
            is_data = True
        except ValueError:
            is_data = bool(re.match(r"^\d{4}-\d{2}-\d{2}(?:[ T]|$)", first_column))
        if is_data:
            raise ValueError(f"File appears to already be headerless: {input_path}")

        first_row = source.readline()
        if not first_row:
            raise ValueError(f"Cannot name an empty recording: {input_path}")
        fields = next(csv.reader([first_row.decode("utf-8-sig")]))
        try:
            timestamp = datetime.fromisoformat(fields[0].strip())
        except ValueError:
            try:
                year, day, hhmm = (int(fields[i]) for i in range(3))
                if not 1 <= day <= (datetime(year + 1, 1, 1) - datetime(year, 1, 1)).days:
                    raise ValueError("Invalid day of year")
                if not 0 <= hhmm // 100 < 24 or not 0 <= hhmm % 100 < 60:
                    raise ValueError("Invalid hour/minute")
                timestamp = datetime(year, 1, 1, hhmm // 100, hhmm % 100) + timedelta(days=day - 1)
            except (ValueError, IndexError, OverflowError) as exc:
                raise ValueError(f"Cannot read first sample timestamp in {input_path}") from exc
        data_path = input_path.with_name(f"{recording_type}_{timestamp:%Y_%m_%d_%H%M}{input_path.suffix}")
        if data_path != input_path:
            base_path = data_path
            counter = 2
            while data_path.exists():
                data_path = base_path.with_name(f"{base_path.stem}_{counter}{base_path.suffix}")
                counter += 1

        if recording_type.lower().startswith("popup_"):
            columns = popup_header(columns)
        header_text = io.StringIO(newline="")
        csv.writer(header_text, lineterminator="\n").writerow(columns)
        saved_header = header_text.getvalue().encode("utf-8")
        header_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with header_path.open("xb") as destination:
                destination.write(saved_header)
        except FileExistsError:
            existing = next(csv.reader(header_path.read_text(encoding="utf-8-sig").splitlines()))
            if existing != columns:
                raise ValueError(f"Header differs from existing {header_path}")

        # Read each chunk before shifting it toward the start of the same file.
        # Explicit seeks keep the buffered read/write positions synchronized.
        read_position = len(header)
        write_position = 0
        while True:
            source.seek(read_position)
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            source.seek(write_position)
            source.write(chunk)
            read_position += len(chunk)
            write_position += len(chunk)
        source.truncate(write_position)

    if data_path != input_path:
        input_path.rename(data_path)
    return data_path, header_path


if __name__ == "__main__":
    folder = Path("/Users/tomw/Documents/VBUS/UTESpac-master/sitePopUp")
    files = [
        path for path in folder.iterdir()
        if path.is_file() and path.suffix.lower() in {".dat", ".csv"}
        and not path.stem.endswith("_header")
    ]
    for input_file in files:
        remove_headers(input_file, output_folder=folder / "Headers")
