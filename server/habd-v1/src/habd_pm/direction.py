'''
*****************************************************************************
* File        : direction.py
* Module      : habd_pm
* Version     : 1.1
* Date        : 28/04/2025
* Description : Train Direction Detection Module
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ----------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*   1.0       13/10/2025  Kiran K    Referenced Direction in Conf File
*****************************************************************************
'''

from habd_log import Log

class DirectionDetector:
    def __init__(self, cfg):
        """Initialize with configuration object."""
        self.station_a = cfg.direction["STATION_UP"]
        self.station_b = cfg.direction["STATION_DOWN"]

    def detect_direction(self, p1_data, p2_data):
        """Detects train direction based on which data list records '1' first."""
        p1_first_1 = self.find_first_1_timestamp(p1_data)
        p2_first_1 = self.find_first_1_timestamp(p2_data)

        if p1_first_1 is not None and p2_first_1 is not None:
            if p1_first_1 < p2_first_1:
                direction = f"{self.station_a}->{self.station_b}"
            else:
                direction = f"{self.station_b}->{self.station_a}"

            Log.logger.info(f"Detected Train Direction: {direction}")
            return direction
        else:
            Log.logger.warning("Could not determine direction. No valid '1' found.")
            return None

    def find_first_1_timestamp(self, data):
        """Finds the first occurrence of '1' in a data list and returns its timestamp."""
        try:
            for row in data[1:]:  # Skip header
                if len(row) >= 2 and row[1].strip() == "1":
                    return float(row[0])  # Return first timestamp where '1' occurs
        except Exception as e:
            Log.logger.error(f"Error processing data: {e}")

        return None