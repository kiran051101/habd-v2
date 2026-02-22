'''
*****************************************************************************
* File        : speed_cal.py
* Module      : habd_pm
* Version     : 1.0
* Date        : 28/04/2025
* Description : Train Speed Calculation Module for Processing Main
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ----------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*****************************************************************************
'''

import csv
from habd_log import Log

class SpeedCalculator:
    def __init__(self, sensor_distance=1.19):
        self.sensor_distance = sensor_distance  # Distance between P1 and P2 (meters)

    def calculate_speed(self, p1_data, p2_data):
        """
        Calculates train speed based on timestamps of first and last '1' groups.
        Detects train direction automatically based on timestamps.

        If both p1_data and p2_data are None, returns None, None
        """

        # Initialize count mismatch flag
        is_count_mismatch = False
    
        # Handle None input cases
        if p1_data is None and p2_data is None:
            Log.logger.error("Received None input for both P1 and P2 data")
            return None, None, is_count_mismatch  # Return None for both speeds and avg_speed

        # Handle single None input case
        if p1_data is None or p2_data is None:
            Log.logger.error("Received None input for one of P1 or P2 data")
            return [], 0.0, is_count_mismatch  # Return empty list for single None case

        p1_groups = self.get_groups_of_ones(p1_data)
        p2_groups = self.get_groups_of_ones(p2_data)

        if not p1_groups or not p2_groups:
            Log.logger.warning("No valid '1' groups found in P1 or P2 data.")
            return [], 0.0, is_count_mismatch  # No speeds available

        # Check if group counts match
        if len(p1_groups) != len(p2_groups):
            Log.logger.warning(f"Mismatch in group counts: P1={len(p1_groups)}, P2={len(p2_groups)}")
            is_count_mismatch = True  # Set count mismatch flag to true
            return [], 0.0, is_count_mismatch  # Return empty list if mismatch occurs

        speeds = []
        for p1_group, p2_group in zip(p1_groups, p2_groups):
            try:
                # Determine train direction by comparing first timestamps
                if p1_group[0] < p2_group[0]:
                    # Train moving P1→P2 (P1 detected first)
                    speed = self._calculate_single_speed(p1_group[0], p2_group[-1])
                    if speed:
                        speeds.append(speed)
                        Log.logger.info(f"P1 -> P2 Speed: {speed:.2f} km/h")
                else:
                    # Train moving P2→P1 (P2 detected first)
                    speed = self._calculate_single_speed(p2_group[0], p1_group[-1])
                    if speed:
                        speeds.append(speed)
                        Log.logger.info(f"P2 -> P1 Speed: {speed:.2f} km/h")
                
            except (IndexError, TypeError) as e:
                Log.logger.error(f"Error calculating speed for group: {e}")
                continue

        avg_speed = round(sum(speeds) / len(speeds), 1) if speeds else 0.0  # Calculate average speed rounded to 1 decimal place

        return speeds, avg_speed, is_count_mismatch  # Returns list of speeds and avg speed

    def _calculate_single_speed(self, t1, t2):
        """Helper method to calculate speed given two timestamps"""
        time_diff = t2 - t1  # Time taken to travel sensor_distance
        
        # Use absolute value to handle both directions properly
        time_diff = abs(time_diff)
        
        if time_diff > 0:
            speed_mps = self.sensor_distance / time_diff  # Speed in meters per second
            speed_kmph = speed_mps * 3.6  # Convert to km/h
            return round(speed_kmph, 2)  # Round to 2 decimal places
        else:
            Log.logger.warning(f"Zero time difference between sensors")
            return None

    def get_groups_of_ones(self, data):
        """Extracts groups of consecutive '1's and returns their timestamps."""
        groups = []
        current_group = []

        try:
            # Check if data is valid
            if not data or len(data) <= 1:
                Log.logger.warning("Insufficient data for processing")
                return []

            for row in data[1:]:  # Skip header
                try:
                    if len(row) >= 2 and row[1] is not None and row[0] is not None and row[1].strip() == "1":
                        current_group.append(float(row[0]))
                    elif current_group:  # If '1' sequence ends, store the group
                        groups.append(current_group)
                        current_group = []
                except (TypeError, ValueError, AttributeError) as e:
                    # Skip rows with null or invalid values
                    Log.logger.warning(f"Skipping invalid row: {e}")
                    continue

            if current_group:  # Store last group if it ends at EOF
                groups.append(current_group)

        except Exception as e:
            Log.logger.error(f"Error processing data: {e}")
            return []  # Return empty list on error

        return groups  # List of lists (each list contains timestamps of a '1' group)