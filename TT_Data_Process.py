# Thomas Wright
# u1474964
# This script is used to process raw Campbell data into CSV format data

from camp2ascii import camp2ascii, toa5_to_pandas
from camp2ascii import headers
import pandas as pd
from pathlib import Path
import re

headers.MAX_FORMAT = 126

# Function for converting raw data to CSV format
def process_campbell_data(input_file, input_folder=None, output_folder=None):
    print("\n\n----------------------------\nProcessing file:", input_file)

    try:
        # File renaming logic
        # If output_file is not provided, create a default name based on input_file

        if input_folder is not None:
            input_file = input_folder / input_file

        if output_folder is None:
            output_folder = input_folder / "processed"
        else:
            output_folder = Path(output_folder)

        # Check if input file contains any data
        dataframes = camp2ascii(input_file, output_folder, output_format=4)
        has_data = False
        
        for df in dataframes:
            if not df.empty:
                has_data = True
                break

        # Haha using C single line garbage
        if not has_data: print(f"No data found in {input_file}. Skipping processing."); return;

        # Convert raw to TOA5 format
        for toa5_file in camp2ascii(input_file, output_folder):
            toa5_file_path = Path(toa5_file)

            # Convert TOA5 to pandas DataFrame
            df = toa5_to_pandas(toa5_file_path, index_col=None)

            # Name the CSV using the first sample's date and the input name.
            first_timestamp = pd.to_datetime(df["TIMESTAMP"].iloc[0], errors="coerce")

            print(f"First timestamp in {toa5_file_path}: {first_timestamp}")

            if pd.isna(first_timestamp):
                raise ValueError(f"Invalid first timestamp in {toa5_file_path}")
            # Strip the numbers from the end of the input file name and append the date of the first sample.
            base_name = re.sub(r"\d+$", "", input_file.stem).rstrip("_")
            # Add the date of the first sample to the base name
            dated_name = f"{base_name}_{first_timestamp:%Y_%m_%d_%H%M}"
            csv_file_path = output_folder / f"{dated_name}.csv"
            counter = 2
            # Check if the CSV file already exists, and if so, append a counter to the name
            while csv_file_path.exists():
                csv_file_path = output_folder / f"{dated_name}_{counter}.csv"
                counter += 1
            # Column names are stored in the dataset's separate header files.
            df.to_csv(csv_file_path, index=False, header=False)

            toa5_file_path.unlink()  # Delete the TOA5 file after processing

        print(f"CSV file created: {csv_file_path}\n-----------------------------\n")

    except Exception as e:
        print(f"Error processing {input_file}: {e}")

# Plug the file path in to process the data
folder = Path("/Users/tomw/Desktop/11-16/Pop-Up_Campbell")
files = [path.name for path in folder.iterdir() if path.is_file() and path.suffix == '.dat']


for input_file in files:
    process_campbell_data(input_file, input_folder=folder, output_folder="/Users/tomw/Documents/VBUS/LEMSv3/Data/FleetBlock_Data/PopUp/Campbell")
