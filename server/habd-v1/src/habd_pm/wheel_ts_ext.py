'''
*****************************************************************************
* File        : wheel_ts_ext.py
* Module      : habd_pm
* Version     : 1.1
* Date        : 28/04/2025
* Description : Wheel Timestamp Extraction Module for Processing Main
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ----------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*   1.1       05/01/2026  Kiran K    Added configurable primary sensor selection
*****************************************************************************
'''

import csv
from habd_log import Log

class WheelTimestampExtractor:
    # ============================================================
    # CONFIGURATION: Change this to select primary sensor
    # ============================================================
    PRIMARY_SENSOR = "p1"  # Options: "p1" or "p2"
    # ============================================================
    
    def __init__(self, primary_sensor=None):
        """
        Initialize the extractor with optional primary sensor override.
        
        Args:
            primary_sensor (str, optional): Override for PRIMARY_SENSOR. 
                                           Use "p1" or "p2". Defaults to class-level setting.
        """
        if primary_sensor is not None:
            if primary_sensor.lower() not in ["p1", "p2"]:
                Log.logger.warning(f"Invalid primary_sensor '{primary_sensor}'. Using default: {self.PRIMARY_SENSOR}")
            else:
                self.primary_sensor = primary_sensor.lower()
        else:
            self.primary_sensor = self.PRIMARY_SENSOR.lower()
        
        Log.logger.info(f"WheelTimestampExtractor initialized with PRIMARY_SENSOR: {self.primary_sensor.upper()}")
    
    def extract_timestamps(self, p1_data, p2_data):
        """
        Extracts timestamps and axle counts from data lists for P1 and P2 using edge detection.
        The primary sensor (configured via PRIMARY_SENSOR) is used for main wheel timestamps.
        """

        # Dictionary to store timestamps and axle data
        timestamps = {
            "wheel_arr_ts_p1": [], "wheel_dep_ts_p1": [],
            "wheel_arr_ts_p2": [], "wheel_dep_ts_p2": [],
            "axle_ids_p1": [], "axle_ids_p2": [],
            "no_of_axles_p1": 0, "no_of_axles_p2": 0
        }

        try:
            for sensor, data in [("p1", p1_data), ("p2", p2_data)]:
                axle_count = 0
                prev_value = "0"  # Initialize with "0" to detect first rising edge
                current_group = []

                for row in data[1:]:  # Skip header
                    if len(row) >= 2:
                        current_value = row[1].strip()
                        
                        # Detect rising edge (0 to 1 transition)
                        if prev_value == "0" and current_value == "1":
                            # Start of a new axle detection
                            current_group = [float(row[0])]
                            
                        # If we're in a group of 1's, keep tracking
                        elif current_value == "1" and current_group:
                            current_group.append(float(row[0]))
                            
                        # Detect falling edge (1 to 0 transition)
                        elif prev_value == "1" and current_value == "0" and current_group:
                            # End of current axle detection
                            timestamps[f"wheel_arr_ts_{sensor}"].append(float(format(current_group[0], '.6f')))
                            timestamps[f"wheel_dep_ts_{sensor}"].append(float(format(current_group[-1], '.6f')))
                            
                            axle_count += 1
                            timestamps[f"axle_ids_{sensor}"].append(axle_count)
                            current_group = []
                            
                        prev_value = current_value

                # Handle case where data ends while still in a "1" state
                if current_group:
                    timestamps[f"wheel_arr_ts_{sensor}"].append(float(format(current_group[0], '.6f')))
                    timestamps[f"wheel_dep_ts_{sensor}"].append(float(format(current_group[-1], '.6f')))
                    
                    axle_count += 1
                    timestamps[f"axle_ids_{sensor}"].append(axle_count)

                timestamps[f"no_of_axles_{sensor}"] = axle_count
                Log.logger.info(f"Extracted {axle_count} axles for {sensor.upper()} using edge detection.")

            # Add primary sensor designation
            timestamps["primary_sensor"] = self.primary_sensor
            
            # Copy primary sensor data to generic keys for backward compatibility
            timestamps["wheel_arr_ts"] = timestamps[f"wheel_arr_ts_{self.primary_sensor}"]
            timestamps["wheel_dep_ts"] = timestamps[f"wheel_dep_ts_{self.primary_sensor}"]
            timestamps["axle_ids"] = timestamps[f"axle_ids_{self.primary_sensor}"]
            timestamps["no_of_axles"] = timestamps[f"no_of_axles_{self.primary_sensor}"]
            
            Log.logger.info(f"Primary sensor {self.primary_sensor.upper()} data copied to generic timestamp keys.")

        except Exception as e:
            Log.logger.error(f"Error processing data: {e}")

        return timestamps


# # Example usage:
# if __name__ == "__main__":
#     # Method 1: Use class-level configuration (change PRIMARY_SENSOR at top)
#     extractor1 = WheelTimestampExtractor()
    
#     # Method 2: Override at instantiation
#     extractor2 = WheelTimestampExtractor(primary_sensor="p2")
    
#     # Method 3: Change class variable before creating instance
#     WheelTimestampExtractor.PRIMARY_SENSOR = "p2"
#     extractor3 = WheelTimestampExtractor()