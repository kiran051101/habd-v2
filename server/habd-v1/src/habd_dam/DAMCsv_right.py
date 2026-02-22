'''
*****************************************************************************
* File        : DAMCsv_right.py
* Module      : habd_dam
* Version     : 1.1
* Date        : 28/04/2025
* Description : HABD Right Temperature (RT) Data Acquisition CSV Management and Plotting Class
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ------------------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*   1.1       10/06/2025  Kiran K    Referenced to read data from configuration file
*****************************************************************************
'''

import os
import sys
import threading
import time
import pandas as pd
import matplotlib.pyplot as plt
from datetime import datetime

sys.path.insert(1, "/home/l2m/habd-v1/src/habd_common")

from habd_log import *
from habd_conf_left import ConfRead


class DAMCsv:
    def __init__(self, csv_path=None):
        """Initialize DAMCsv with configuration parameters."""
        cfg = ConfRead()
        cfg.read_cfg('/home/l2m/habd-v1/config/habd-right.conf')

        # If no csv_path is provided, use the default from the config file
        self.csv_path = csv_path if csv_path else cfg.csv["INPCSV_PATH"]
        #self.csv_path = cfg.csv["CSV_PATH"]
        self.output_plot_path = cfg.csv["OUTPUT_PLOT_PATH"]
        self.csv_file_prefix = cfg.csv["CSV_FILE_PREFIX"]
        self.csv_file_extension = cfg.csv["CSV_FILE_EXTENSION"]
        self.col_header = cfg.csv["CSV_COLUMN_HEADER"]
        self.max_csv_files = cfg.csv["MAX_CSV_FILES"]
        self.csv_file = None
        self.csv_file_ptr = None
        self.csv_time_sorted_list = []
        self.csv_list_length = 0
        self.csv_filename = None  
        self.monitoring = False
        self.monitor_thread = None  

        # Ensure CSV and output plot directories exist
        for path in [self.csv_path, self.output_plot_path]:
            if not os.path.exists(path):
                os.makedirs(path)
                Log.logger.info(f"Created directory: {path}")

    def create_csv(self):
        """Create or open a CSV file with a dynamically generated filename."""
        try:
            timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            filename = f"{self.csv_file_prefix}{timestamp}{self.csv_file_extension}"
            self.csv_file = os.path.join(self.csv_path, filename)

            # Open file in append mode
            self.csv_file_ptr = open(self.csv_file, "a")

            # Write header if the file is new
            if os.path.getsize(self.csv_file) == 0:
                self.csv_file_ptr.write(self.col_header + "\n")
                Log.logger.info(f"Header written to CSV file: {self.csv_file}")
                
            self.csv_filename = filename  
        except Exception as e:
            Log.logger.critical(f"Error creating CSV file: {e}")
            self.csv_file_ptr = None

    def write_data(self, seq_no, timestamp, temperature):
        """Write seq_no, timestamp, and temperature to the CSV file."""
        try:
            if not self.csv_file_ptr:
                Log.logger.warning("CSV file pointer is not initialized. Creating a new file.")
                self.create_csv()

            if self.csv_file_ptr:
                if temperature is None:
                    Log.logger.warning("Temperature is None. Skipping write operation.")
                    return

                data = f"{seq_no}|{timestamp:.6f}|{temperature:.1f}\n"
                self.csv_file_ptr.write(data)
                self.csv_file_ptr.flush()
                Log.logger.info(f"Written to CSV: {data.strip()}")
            else:
                Log.logger.warning("Failed to initialize CSV file pointer. Cannot write data.")
        except Exception as e:
            Log.logger.critical(f"Error writing data to CSV: {e}")

    def close_csv(self):
        """Close the current CSV file."""
        if self.csv_file_ptr:
            try:
                self.csv_file_ptr.close()
                self.csv_file_ptr = None
                Log.logger.info(f"Closed CSV File: {self.csv_file}")
                return self.csv_filename
            except Exception as e:
                Log.logger.critical(f"Error closing CSV file: {e}")
                return None

    def get_csv_file_list(self):
        """Retrieve the list of CSV files sorted by modification time."""
        try:
            if not os.path.exists(self.csv_path):
                os.makedirs(self.csv_path)
                self.csv_time_sorted_list = []
                self.csv_list_length = 0
            else:
                csv_files = [f for f in os.listdir(self.csv_path) if f.endswith('.csv')]
                new_csv_list = sorted(
                    [os.path.join(self.csv_path, f) for f in csv_files], key=os.path.getmtime
                )
                if len(new_csv_list) != self.csv_list_length:
                    self.csv_time_sorted_list = new_csv_list
                    self.csv_list_length = len(self.csv_time_sorted_list)
                    Log.logger.info(f"{self.csv_path} contains {self.csv_list_length} CSV files.")
        except Exception as e:
            Log.logger.critical(f"Error retrieving CSV file list: {e}")

    def manage_csv_files(self):
        """Delete the oldest CSV file if count exceeds max limit."""
        if self.csv_list_length > self.max_csv_files:
            oldest_csv = self.csv_time_sorted_list.pop(0)
            try:
                os.remove(oldest_csv)
                self.csv_list_length -= 1
                Log.logger.warning(f"Removed old CSV: {oldest_csv}")

                png_file = os.path.join(
                    self.output_plot_path, os.path.basename(oldest_csv).replace('.csv', '.png')
                )
                if os.path.exists(png_file):
                    os.remove(png_file)
                    Log.logger.warning(f"Removed PNG: {png_file}")

            except Exception as e:
                Log.logger.critical(f"Unable to remove files: {e}")

    def start_csv_monitoring(self, interval=3):
        """Start periodic monitoring of CSV files."""
        if not self.monitoring:
            self.monitoring = True
            self.monitor_thread = threading.Thread(target=self._monitor_csv_files, args=(interval,))
            self.monitor_thread.daemon = True
            self.monitor_thread.start()
            Log.logger.info("Started CSV monitoring thread.")

    def stop_csv_monitoring(self):
        """Stop the CSV monitoring thread."""
        self.monitoring = False
        if self.monitor_thread and self.monitor_thread.is_alive():
            self.monitor_thread.join()
            Log.logger.info("Stopped CSV monitoring thread.")

    def _monitor_csv_files(self, interval):
        """Periodic task for managing CSV files."""
        while self.monitoring:
            self.get_csv_file_list()
            self.manage_csv_files()
            time.sleep(interval)

    def plot_csv_files(self):
        """Plot data from saved CSV files."""
        csv_files = [f for f in os.listdir(self.csv_path) if f.endswith('.csv')]
        for file in csv_files:
            file_path = os.path.join(self.csv_path, file)
            try:
                # Read CSV while skipping the first row (header)
                data = pd.read_csv(file_path, sep="|", skiprows=[0], usecols=[1, 2], names=["Timestamp", "Temperature"])
                
                # Ensure the required columns exist
                if "Timestamp" in data.columns and "Temperature" in data.columns:
                    plt.figure(figsize=(10, 6))
                    plt.plot(data["Timestamp"], data["Temperature"], marker='o', linestyle='-')
                    plt.title(f"Temperature Plot for {file}")
                    plt.xlabel("Timestamp")
                    plt.ylabel("Temperature (°C)")
                    plt.grid(True)

                    plot_filename = os.path.join(self.output_plot_path, file.replace('.csv', '.png'))
                    plt.savefig(plot_filename)
                    plt.close()
                    Log.logger.info(f"Plot saved as {plot_filename}")
            except Exception as e:
                Log.logger.critical(f"Error plotting file {file}: {e}")
    
    '''
    def plot_csv_files(self):
            """Plot data from saved CSV files."""
            csv_files = [f for f in os.listdir(self.csv_path) if f.endswith('.csv')]
            for file in csv_files:
                file_path = os.path.join(self.csv_path, file)
                try:
                    data = pd.read_csv(file_path, sep="|")
                    if "Timestamp" in data.columns and "Temperature" in data.columns:
                        data['Elapsed Time (ms)'] = (data['Timestamp'] - data['Timestamp'].iloc[0]) * 1000
                        plt.figure(figsize=(10, 6))
                        plt.plot(data['Elapsed Time (ms)'], data['Temperature'], marker='o', linestyle='-')
                        plt.title(f"Temperature Plot for {file}")
                        plt.xlabel("Elapsed Time (ms)")
                        plt.ylabel("Temperature (°C)")
                        plt.grid(True)

                        plot_filename = os.path.join(self.output_plot_path, file.replace('.csv', '.png'))
                        plt.savefig(plot_filename)
                        plt.close()
                        Log.logger.info(f"Plot saved as {plot_filename}")
                except Exception as e:
                    Log.logger.critical(f"Error plotting file {file}: {e}")
    '''

'''
    if __name__ == "__main__":
    dam_csv = DAMCsv()
    dam_csv.create_csv()
    dam_csv.write_data(1, time.time(), 25.3)
    dam_csv.close_csv()
    dam_csv.start_csv_monitoring()
    dam_csv.plot_csv_files()
'''