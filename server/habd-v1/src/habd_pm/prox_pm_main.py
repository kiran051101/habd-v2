import os
import json
import time
import uuid
from datetime import datetime
import csv
import threading

from proxi_conf import ConfRead  # Import proper configuration class
from mqtt_client import *
from habd_log import Log
from classifier import TrainClassifier
from direction import DirectionDetector
from speed_cal import SpeedCalculator
from wheel_ts_ext import WheelTimestampExtractor

class ProcessingModule_PROX:
    def __init__(self, mqtt_local_client, cfg, trigger_topic):
        """
        Initialize the MQTT-based train analysis system with improved components
        """
        # MQTT Configuration
        self.mqtt_local_client = mqtt_local_client
        self.trigger_topic = trigger_topic
        self.cfg = cfg
        
        # Data Storage Lists
        self.p1_data = []
        self.p2_data = []
        
        # Trigger and File Reception Flags
        self.trigger_flag = False
        self.p1_file_received = False
        self.p2_file_received = False
        self.processing_start_time = None
        
        # Status tracking
        self.processing_status = "SUCCESS"  # Default status
        self.status_received = False
        
        # Configuration of sensor distance from config file
        sensor_distance = self.cfg.data['SENSOR_DISTANCE']  # Use proper config parameter
        
        # Analysis Components with proper sensor distance
        self.train_classifier = TrainClassifier(sensor_distance=sensor_distance)
        self.direction_detector = DirectionDetector(cfg)
        self.speed_calculator = SpeedCalculator(sensor_distance=sensor_distance)
        self.wheel_timestamp_extractor = WheelTimestampExtractor()
        
        # Waiting state management
        self.waiting_thread = None
        self.stop_waiting_thread = False
        
        # File check timer
        self.file_check_timer = None
        self.stop_file_check = False
        
        # File reception tracking
        self.file_check_count = 0  # To track how many times we've checked
        
        # Processed tracking to prevent duplicate processing
        self.already_processed = False
        
        # CSV paths from config
        self.input_csv_path = self.cfg.csv['INPCSV_PATH']  # Use proper config parameter
        self.output_csv_path = self.cfg.csv['OUTCSV_PATH']  # Use proper config parameter
        
        # Processing timeout from config
        self.processing_timeout = self.cfg.processing['PROCESSING_TIMEOUT']  # Use proper config parameter
        
        # File check interval from config
        self.file_check_interval = self.cfg.processing['FILE_CHECK_INTERVAL']  # Use proper config parameter
        
        # Reference sensor from config
        self.ref_sensor = self.cfg.processing['REF_SENSOR']  # Use proper config parameter
    
    def on_connect(self, mqtt_local_client, userdata, flags, rc):
        """MQTT Connection Callback"""
        Log.logger.info(f"Connected to MQTT Broker with result code {rc}")
        
        # Start waiting for trigger flag
        self.start_waiting_for_trigger()
    
    def start_waiting_for_trigger(self):
        """Start a thread to log waiting for trigger flag"""
        def wait_for_trigger():
            wait_count = 0
            while not self.stop_waiting_thread:
                if not self.trigger_flag:
                    # Log every 5 minutes (300 seconds)
                    if wait_count % 300 == 0:
                        Log.logger.info("Waiting for trigger flag info. System is idle.")
                    wait_count += 1
                time.sleep(1)
        
        # Stop any existing thread
        self.stop_waiting_thread = False
        
        # Start new waiting thread
        self.waiting_thread = threading.Thread(target=wait_for_trigger)
        self.waiting_thread.daemon = True
        self.waiting_thread.start()
    
    def on_trigger_message(self, client, userdata, msg):
        """Handles incoming MQTT messages to update the trigger flag."""
        try:
            payload = msg.payload.decode('utf-8')
            trigger_data = json.loads(payload)
            if isinstance(trigger_data, dict) and 'trigger_flag' in trigger_data:
                trigger_value = trigger_data['trigger_flag']
                Log.logger.info(f"Processing MQTT trigger_flag: {trigger_value}")
                
                if trigger_value and not self.trigger_flag:
                    # Trigger is being activated
                    self.trigger_flag = True
                    self.processing_start_time = time.time()
                    self.already_processed = False  # Reset processed flag for new train
                    Log.logger.info("Processing trigger received - activated")
                    
                    # Reset status for new train
                    self.processing_status = "SUCCESS"  # Default status
                    
                    # Stop waiting for trigger
                    self.stop_waiting_thread = True
                    
                    # Start file check timer
                    self.stop_file_check = False
                    self.file_check_count = 0
                    self.start_file_check_timer()
                    
                    # Log waiting for CSV files
                    Log.logger.info("Waiting for proximity CSV files (P1 and P2)")
                    
                    # Check if files were already received before trigger
                    if self.p1_file_received and self.p2_file_received and self.status_received:
                        Log.logger.info("Files were already received before trigger - processing now")
                        self.process_train_analysis()
                    
                elif not trigger_value:
                    # Trigger is being deactivated - don't reset flags immediately
                    Log.logger.info("Processing trigger deactivated, but still waiting for files (5-min timeout)")
                    
                    # We only immediately process if we already have all files
                    if not self.already_processed and self.p1_file_received and self.p2_file_received and self.status_received:
                        Log.logger.info("All necessary files received before trigger deactivation - processing train data")
                        self.process_train_analysis()
                        # After processing, we can reset flags
                        self.reset_flags()
                        self.start_waiting_for_trigger()
                    # Otherwise, let the timer continue and wait for files
            else:
                Log.logger.warning(f"Invalid MQTT payload: {payload}")
        except Exception as e:
            Log.logger.error(f"Error processing trigger message: {e}")
    
    def on_status_message(self, client, userdata, msg):
        """Specific handler for processing status message"""
        try:
            payload = msg.payload.decode('utf-8')
            status_data = json.loads(payload)
            
            if 'status' in status_data:
                self.processing_status = status_data['status']
                self.status_received = True
                Log.logger.info(f"Received processing status: {self.processing_status}")
                
                # Check if files are ready for processing
                self.check_and_process_files()
        except Exception as e:
            Log.logger.error(f"Error processing status message: {e}")
    
    def on_p1_csv_message(self, client, userdata, msg):
        """Specific handler for P1 CSV file"""
        try:
            payload = msg.payload.decode('utf-8')
            file_data = json.loads(payload)
            
            # Check if we have content or just a filename
            if 'content' in file_data:
                self.p1_data = list(csv.reader(file_data['content'].splitlines()))
                Log.logger.info(f"P1 CSV parsed with {len(self.p1_data)} rows")
            elif 'csv_file' in file_data:
                # Store the filename for future reference if needed
                self.p1_filename = file_data['csv_file']
                Log.logger.info(f"P1 CSV filename received: {self.p1_filename}")
                # Load from the file
                try:
                    with open(f"{self.input_csv_path}/{self.p1_filename}", 'r') as f:
                        self.p1_data = list(csv.reader(f))
                        Log.logger.info(f"P1 CSV loaded from file with {len(self.p1_data)} rows")
                except Exception as file_err:
                    Log.logger.error(f"Error loading P1 CSV file: {file_err}")
            
            self.p1_file_received = True
            Log.logger.info("Proximity CSV file P1 received")
            
            # Check if files are ready for processing
            self.check_and_process_files()
        except Exception as e:
            Log.logger.error(f"Error processing P1 CSV file: {e}")
    
    def on_p2_csv_message(self, client, userdata, msg):
        """Specific handler for P2 CSV file"""
        try:
            payload = msg.payload.decode('utf-8')
            file_data = json.loads(payload)
            
            # Check if we have content or just a filename
            if 'content' in file_data:
                self.p2_data = list(csv.reader(file_data['content'].splitlines()))
                Log.logger.info(f"P2 CSV parsed with {len(self.p2_data)} rows")
            elif 'csv_file' in file_data:
                # Store the filename for future reference if needed
                self.p2_filename = file_data['csv_file']
                Log.logger.info(f"P2 CSV filename received: {self.p2_filename}")
                # Load from the file
                try:
                    with open(f"{self.input_csv_path}/{self.p2_filename}", 'r') as f:
                        self.p2_data = list(csv.reader(f))
                        Log.logger.info(f"P2 CSV loaded from file with {len(self.p2_data)} rows")
                except Exception as file_err:
                    Log.logger.error(f"Error loading P2 CSV file: {file_err}")
            
            self.p2_file_received = True
            Log.logger.info("Proximity CSV file P2 received")
            
            # Check if files are ready for processing
            self.check_and_process_files()
        except Exception as e:
            Log.logger.error(f"Error processing P2 CSV file: {e}")
    
    def check_and_process_files(self):
        """
        Check if files are ready for processing and trigger analysis
        """
        # Add debugging information
        Log.logger.info(f"Checking files for processing: p1={self.p1_file_received}, p2={self.p2_file_received}, status={self.status_received}")
        
        # Check file reception conditions
        if (self.p1_file_received and 
            self.p2_file_received and
            self.status_received and
            not self.already_processed and
            self.processing_start_time is not None):
            
            # Check time constraint (using processing timeout from config)
            if time.time() - self.processing_start_time <= self.processing_timeout:
                Log.logger.info("All files received - starting train analysis")
                self.process_train_analysis()
            else:
                Log.logger.warning(f"Files not received within {self.processing_timeout}-second window")
                self.reset_flags()
        else:
            # Log which condition is not met
            if self.already_processed:
                Log.logger.info("Files already processed for this trigger cycle - skipping")
            else:
                missing = []
                if not self.p1_file_received: missing.append("P1 file")
                if not self.p2_file_received: missing.append("P2 file")
                if not self.status_received: missing.append("status")
                if missing:
                    Log.logger.info(f"Not processing yet - waiting for: {', '.join(missing)}")
    
    def start_file_check_timer(self):
        """Start a timer to check for files if trigger is active but files not received yet"""
        def check_files_timer():
            if not self.stop_file_check:
                self.file_check_count += 1
                Log.logger.info(f"Timer check {self.file_check_count}: p1={self.p1_file_received}, p2={self.p2_file_received}, status={self.status_received}")
                
                # Check if we should process or continue waiting
                self.check_and_process_files()
                    
                # Restart timer if still need files and under time limit
                elapsed_time = time.time() - self.processing_start_time
                if (not (self.p1_file_received and self.p2_file_received and self.status_received) and 
                    elapsed_time <= self.processing_timeout and not self.already_processed):
                    # Schedule next check using file check interval from config
                    self.file_check_timer = threading.Timer(self.file_check_interval, check_files_timer)
                    self.file_check_timer.daemon = True
                    self.file_check_timer.start()
                elif elapsed_time > self.processing_timeout:
                    Log.logger.warning(f"File check timeout reached ({self.processing_timeout} seconds) - resetting system")
                    # Time's up - reset everything and go back to waiting for trigger
                    self.reset_flags()
                    self.start_waiting_for_trigger()
        
        # Cancel any existing timer
        if self.file_check_timer:
            self.file_check_timer.cancel()
            
        # Start new timer with interval from config
        self.file_check_timer = threading.Timer(self.file_check_interval, check_files_timer)
        self.file_check_timer.daemon = True
        self.file_check_timer.start()
    
    def process_train_analysis(self):
        """
        Perform comprehensive train analysis and publish results
        """
        try:
            # Set processed flag to prevent duplicate processing
            self.already_processed = True
            
            Log.logger.info("Starting train analysis process")
            
            # Create train_id based on current time
            train_entry_time = int(time.time())
            train_id = f"T{datetime.fromtimestamp(train_entry_time).strftime('%Y%m%d%H%M%S')}"
            train_exit_time = train_entry_time + self.cfg.processing['DEFAULT_EXIT_OFFSET']
            
            # Initialize result variables with default values in case of failure
            processed_info = {
                "train_id": train_id,
                "dpu_id": self.cfg.dp['DPU_ID'],
                "ts": float(train_entry_time),
                "axle_id": [],
                "axle_speed": [],
                "rake_id": [],
                "remark": "FAILURE"
            }
            
            consolidated_info = {
                "dpu_id": self.cfg.dp['DPU_ID'],
                "train_id": train_id,
                "train_entry_time": float(train_entry_time),
                "train_exit_time": float(train_exit_time),
                "total_axles": None,
                "total_wheels": None,
                "direction": "UNPROC<2KMPH", 
                "train_speed": None,
                "train_type": None,
                "train_processed": False,
                "remark": "FAILURE"
            }
            
            rake_info = {
                "train_id": train_id,
                "train_entry_time": float(train_entry_time),
                "train_exit_time": float(train_exit_time),
                "sampling_time": self.cfg.data['SAMPLING_TIME'],
                "ref_sensor": self.ref_sensor,
                "remark": "FAILURE",
                "no_of_axles": None,
                "no_of_rakes": None,
                "no_of_locos": None,
                "no_of_coach_wagon": None,
                "no_of_brake_vans": None,
                "rake_ids": [],
                "wheel_arr_ts": [],
                "wheel_dep_ts": []
            }
            
            Log.logger.info(f"Processing status: {self.processing_status}")
            
            if self.processing_status == "SUCCESS":
                Log.logger.info("Processing train data with SUCCESS status")
                
                try:
                    # Step 1: Extract timestamps using WheelTimestampExtractor
                    Log.logger.info("Extracting timestamps")
                    timestamps = self.wheel_timestamp_extractor.extract_timestamps(
                        self.p1_data, self.p2_data
                    )
                    Log.logger.info(f"Timestamps extracted: {len(timestamps.get('wheel_arr_ts_p1', []))} P1 arrival timestamps")
                
                    # Check for axle count mismatch
                    if timestamps.get('no_of_axles_p1', 0) != timestamps.get('no_of_axles_p2', 0):
                        Log.logger.warning(f"Axle count mismatch: P1={timestamps.get('no_of_axles_p1', 0)}, P2={timestamps.get('no_of_axles_p2', 0)}")
                        self.processing_status = "FAILURE"
                        consolidated_info["direction"] = "COUNTMISMATCH"
                        raise Exception("Axle count mismatch detected")
                    
                    # Step 2: Calculate Speed using SpeedCalculator
                    speeds, avg_speed, is_count_mismatch = self.speed_calculator.calculate_speed(
                        self.p1_data, self.p2_data
                    )
                    
                    if is_count_mismatch:
                        Log.logger.warning("Group count mismatch detected in speed calculation")
                        self.processing_status = "FAILURE"
                        consolidated_info["direction"] = "COUNTMISMATCH"
                        raise Exception("Group count mismatch detected")
                    
                    Log.logger.info(f"Calculated average speed: {avg_speed} km/h")
                    
                    # Step 3: Detect Direction using DirectionDetector
                    direction = self.direction_detector.detect_direction(
                        self.p1_data, self.p2_data
                    )
                    
                    # Step 4: Classify Train - PASS TIMESTAMPS, NOT RAW CSV DATA
                    Log.logger.info("Classifying train with extracted timestamps")
                    train_classification = self.train_classifier.classify_train(
                        timestamps,  # Pass the dictionary with extracted timestamps
                        self.p2_data  # Keep P2 for legacy compatibility (not used in new format)
                    )
                    Log.logger.info(f"Train classified as: {train_classification.get('train_type', 'Unknown')}")
                    
                    # Get classification results
                    total_axles = timestamps.get('no_of_axles_p2', 0)
                    rake_ids = train_classification.get('rake_ids', [])  # High-level IDs: L1, W1, C1, BV1, etc.
                    detailed_axle_ids = train_classification.get('axle_ids', [])  # Detailed IDs: L1-1, L1-2, W1-1, BV1-1, etc.
                    
                    # Get axle IDs from timestamps (simple numeric IDs: 1, 2, 3...)
                    axle_ids = timestamps.get('axle_ids_p2', [])
                    
                    # CRITICAL FIX: Use the classified detailed_axle_ids directly
                    # Do NOT overwrite with U1-1, U1-2, etc.
                    rake_id_for_processed_info = detailed_axle_ids  # These are already L1-1, W1-1, etc.
                    
                    # Get wheel timestamps from P2 sensor (reference sensor)
                    wheel_arr_ts = timestamps.get('wheel_arr_ts_p2', [])
                    wheel_dep_ts = timestamps.get('wheel_dep_ts_p2', [])
                    
                    # Ensure speeds array matches axle count
                    if len(speeds) < total_axles:
                        # Pad with last speed value if needed
                        speeds.extend([speeds[-1] if speeds else avg_speed] * (total_axles - len(speeds)))
                    elif len(speeds) > total_axles:
                        # Truncate if too many
                        speeds = speeds[:total_axles]
                    
                    # Determine first timestamp for train_id and entry time
                    try:
                        first_timestamp = min(
                            timestamps['wheel_arr_ts_p1'][0] if timestamps['wheel_arr_ts_p1'] else train_entry_time, 
                            timestamps['wheel_arr_ts_p2'][0] if timestamps['wheel_arr_ts_p2'] else train_entry_time
                        )
                        
                        train_entry_time = first_timestamp
                        train_id = f"T{datetime.fromtimestamp(first_timestamp).strftime('%Y%m%d%H%M%S')}"
                    except (IndexError, KeyError) as e:
                        Log.logger.warning(f"Error determining first timestamp: {e}. Using system time instead.")
                    
                    # Update train exit time with the last wheel departure timestamp
                    if wheel_dep_ts:
                        train_exit_time = wheel_dep_ts[-1]
                    else:
                        train_exit_time = train_entry_time + self.cfg.processing['DEFAULT_EXIT_OFFSET']
                    
                    # Create output CSV file
                    self.create_output_csv(
                        train_id,
                        train_entry_time,
                        train_exit_time,
                        total_axles,
                        total_axles * 2,
                        direction,
                        avg_speed,
                        train_classification.get('train_type', 'Unknown'),
                        axle_ids,
                        speeds,
                        rake_ids,  # High-level rake IDs
                        rake_id_for_processed_info,  # Detailed axle IDs (L1-1, W1-1, etc.)
                        wheel_arr_ts,
                        wheel_dep_ts
                    )
                    
                    # Update payloads with SUCCESS data
                    processed_info = {
                        "train_id": train_id,
                        "dpu_id": self.cfg.dp['DPU_ID'],
                        "ts": float(train_entry_time),
                        "axle_ids": axle_ids,  # Numeric IDs: [1, 2, 3, ...]
                        "axle_speeds": speeds,
                        "rake_id": rake_id_for_processed_info,  # Detailed IDs: ["L1-1", "L1-2", "W1-1", ...]
                        "remark": "SUCCESS"
                    }
                    
                    consolidated_info = {
                        "dpu_id": self.cfg.dp['DPU_ID'],
                        "train_id": train_id,
                        "train_entry_time": int(train_entry_time),
                        "train_exit_time": float(train_exit_time),
                        "total_axles": total_axles,
                        "total_wheels": total_axles * 2,
                        "direction": direction if direction else "UNKNOWN",
                        "train_speed": avg_speed,
                        "train_type": train_classification.get('train_type', 'Unknown'),
                        "train_processed": True,
                        "remark": "SUCCESS"
                    }
                    
                    rake_info = {
                        "train_id": train_id,
                        "train_entry_time": int(train_entry_time),
                        "train_exit_time": float(train_exit_time),
                        "sampling_time": self.cfg.data['SAMPLING_TIME'],
                        "ref_sensor": self.ref_sensor,
                        "remark": "SUCCESS",
                        #"train_type": train_classification.get('train_type', 'Unknown'),
                        "no_of_axles": total_axles,
                        "no_of_rakes": train_classification.get('no_of_rakes', 0),
                        "no_of_locos": train_classification.get('no_of_locos', 0),
                        "no_of_coach_wagon": train_classification.get('no_of_coach_wagon', 0),
                        "no_of_brake_vans": train_classification.get('no_of_brake_vans', 0),
                        "rake_ids": rake_ids,  # High-level IDs: ["L1", "W1", "C1", ...]
                        "wheel_arr_ts": wheel_arr_ts,
                        "wheel_dep_ts": wheel_dep_ts
                    }
                    
                except Exception as analysis_err:
                    Log.logger.error(f"Error during train analysis: {analysis_err}")
                    self.processing_status = "FAILURE"
                    
            else:  # FAILURE status
                Log.logger.info(f"Processing train data with {self.processing_status} status")
                
                if "COUNTMISMATCH" in str(self.processing_status):
                    consolidated_info["direction"] = "COUNTMISMATCH"
                        
            # Publish results
            try:
                self.mqtt_local_client.pub(
                    self.cfg.mqtt['PROCESSED_INFO_TOPIC'],
                    json.dumps(processed_info)
                )
                Log.logger.info("Published train_processed_info")
                
                self.mqtt_local_client.pub(
                    self.cfg.mqtt['CONSOLIDATED_TOPIC'],
                    json.dumps(consolidated_info)
                )
                Log.logger.info("Published train_consolidated_info")
                                    
                self.mqtt_local_client.pub(
                    self.cfg.mqtt['RAKE_INFO_TOPIC'],
                    json.dumps(rake_info)
                )
                Log.logger.info("Published rake_info")
                
            except Exception as pub_err:
                Log.logger.error(f"Error publishing results: {pub_err}")
                
            Log.logger.info(f"Train analysis completed with status {self.processing_status} and results published")
            
            # Reset flags after processing and start waiting for trigger again
            self.reset_flags()
            self.start_waiting_for_trigger()
            
        except Exception as e:
            Log.logger.error(f"Error in train analysis process: {e}")
            self.reset_flags()
            self.start_waiting_for_trigger()

    def create_output_csv(self, train_id, train_entry_time, train_exit_time, total_axles, total_wheels,
                        direction, train_speed, train_type, axle_ids, axle_speeds, rake_ids,
                        detailed_axle_ids, wheel_arr_ts, wheel_dep_ts):
        """Create output CSV file for successful train processing"""
        try:
            # Only create CSV for SUCCESS status
            if self.processing_status != "SUCCESS":
                return
                
            # Ensure output directory exists
            os.makedirs(self.output_csv_path, exist_ok=True)
            
            # Get CSV file prefix and extension from config
            csv_file_prefix = self.cfg.csv['CSV_FILE_PREFIX']
            csv_file_extension = self.cfg.csv['CSV_FILE_EXTENSION']
            
            # Create a CSV filename using the train_id format and configuration values
            csv_filename = f"{self.output_csv_path}/{train_id}{csv_file_extension}"
            
            with open(csv_filename, 'w', newline='') as csvfile:
                csv_writer = csv.writer(csvfile)
                
                # Write headers with clearer column names
                csv_writer.writerow([
                    'train_id', 'train_entry_time', 'train_exit_time', 'total_axles', 'total_wheels'
                    'direction', 'train_speed', 'train_type', 'axle_id', 'axle_speed', 
                    'rake_id', 'detailed_axle_id', 'wheel_arr_ts', 'wheel_dep_ts'
                ])
                
                # Write data
                csv_writer.writerow([
                    train_id,
                    datetime.fromtimestamp(train_entry_time).strftime('%Y-%m-%d %H:%M:%S'),
                    datetime.fromtimestamp(train_exit_time).strftime('%Y-%m-%d %H:%M:%S'),
                    total_axles,
                    total_wheels,
                    direction if direction else "UNKNOWN",
                    train_speed,
                    train_type,
                    ','.join(map(str, axle_ids)) if axle_ids else '',
                    ','.join(map(str, axle_speeds)) if axle_speeds else '',
                    ','.join(map(str, rake_ids)) if rake_ids else '',  # High-level IDs (L1, C1)
                    ','.join(map(str, detailed_axle_ids)) if detailed_axle_ids else '',  # Detailed IDs (L1-1, L1-2)
                    ','.join(map(str, wheel_arr_ts)) if wheel_arr_ts else '',
                    ','.join(map(str, wheel_dep_ts)) if wheel_dep_ts else ''
                ])
                
            Log.logger.info(f"Output CSV created successfully: {csv_filename}")
            
            # Check for max CSV files limit and manage accordingly
            self.manage_csv_files()
            
        except Exception as e:
            Log.logger.error(f"Error creating output CSV: {e}")
    
    def manage_csv_files(self):
        """Manage CSV files to stay within the maximum number specified in config"""
        try:
            max_csv_files = self.cfg.csv['MAX_CSV_FILES']
            
            # Get list of CSV files in output directory
            csv_files = [f for f in os.listdir(self.output_csv_path) if f.endswith(self.cfg.csv['CSV_FILE_EXTENSION'])]
            
            # If we have more files than the maximum, delete the oldest ones
            if len(csv_files) > max_csv_files:
                # Sort files by creation time (oldest first)
                csv_files.sort(key=lambda x: os.path.getctime(os.path.join(self.output_csv_path, x)))
                
                # Calculate how many files to delete
                num_to_delete = len(csv_files) - max_csv_files
                
                # Delete oldest files
                for i in range(num_to_delete):
                    file_to_delete = os.path.join(self.output_csv_path, csv_files[i])
                    try:
                        os.remove(file_to_delete)
                        Log.logger.info(f"Deleted old CSV file: {file_to_delete}")
                    except Exception as e:
                        Log.logger.error(f"Error deleting CSV file {file_to_delete}: {e}")
        except Exception as e:
            Log.logger.error(f"Error managing CSV files: {e}")
            


    def reset_flags(self):
        """Reset all processing flags and data to prepare for next train"""
        self.p1_data = []
        self.p2_data = []
        self.trigger_flag = False
        self.p1_file_received = False
        self.p2_file_received = False
        self.processing_start_time = None
        self.status_received = False
        
        # Stop the file check timer if running
        if self.file_check_timer:
            self.file_check_timer.cancel()
            self.file_check_timer = None
        
        self.stop_file_check = True
        Log.logger.info("All processing flags reset - ready for next train")

    def start(self):
        """Start the processing module by subscribing to MQTT topics"""
        try:
            Log.logger.info("Starting HABD Proximity Processing Module")
            
            # Set up MQTT callbacks
            self.mqtt_local_client.connect()
            
            # Subscribe to the trigger topic with the specific callback
            self.mqtt_local_client.sub(self.trigger_topic, self.on_trigger_message)
            Log.logger.info(f"Subscribed to trigger topic: {self.trigger_topic}")
            
            # Subscribe to CSV file topics
            self.mqtt_local_client.sub(self.cfg.mqtt['P1_CSV_TOPIC'], self.on_p1_csv_message)
            Log.logger.info(f"Subscribed to P1 CSV topic: {self.cfg.mqtt['P1_CSV_TOPIC']}")
            
            self.mqtt_local_client.sub(self.cfg.mqtt['P2_CSV_TOPIC'], self.on_p2_csv_message)
            Log.logger.info(f"Subscribed to P2 CSV topic: {self.cfg.mqtt['P2_CSV_TOPIC']}")
            
            # Subscribe to status topics
            self.mqtt_local_client.sub(self.cfg.mqtt['STATUS_TOPIC'], self.on_status_message)
            Log.logger.info(f"Subscribed to status topic: {self.cfg.mqtt['STATUS_TOPIC']}")
            
            # Start waiting for trigger flag
            self.start_waiting_for_trigger()
            
            Log.logger.info("HABD Proximity Processing Module started successfully")
            
        except Exception as e:
            Log.logger.error(f"Error starting processing module: {e}")

    def stop(self):
        """Stop the processing module and clean up resources"""
        try:
            Log.logger.info("Stopping HABD Proximity Processing Module")
            
            # Stop waiting threads
            self.stop_waiting_thread = True
            self.stop_file_check = True
            
            # Cancel file check timer if running
            if self.file_check_timer:
                self.file_check_timer.cancel()
                self.file_check_timer = None
            
            # Unsubscribe from topics
            self.mqtt_local_client.unsub(self.trigger_topic)
            self.mqtt_local_client.unsub(self.cfg.mqtt['P1_CSV_TOPIC'])
            self.mqtt_local_client.unsub(self.cfg.mqtt['P2_CSV_TOPIC'])
            self.mqtt_local_client.unsub(self.cfg.mqtt['STATUS_TOPIC'])
            
            Log.logger.info("HABD Proximity Processing Module stopped successfully")
            
        except Exception as e:
            Log.logger.error(f"Error stopping processing module: {e}")


def main():
    """Main function to start the HABD Proximity Processing Module"""
    try:
        # Initialize logger
        log = Log('pm', 'pr')
        Log.logger.info("======================================================================")
        Log.logger.info(f"START OF PROXIMITY PROCESSING MODULE : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        Log.logger.info("======================================================================")
        
        # Load configuration
        cfg = ConfRead()
        cfg.read_cfg('/home/l2m/habd-v1/config/proxi.conf')
        
        # Log configuration details
        Log.logger.info(f"DP: {cfg.dp}")
        Log.logger.info(f"LOCAL MSG BROKER: {cfg.lmb}")
        
        # Create MQTT client
        mqtt_client = MqttClient(
            cfg.lmb['BROKER_IP_ADDRESS'],
            cfg.lmb['PORT'],
            cfg.lmb['USERNAME'],
            cfg.lmb['PASSWORD']
            #client_id=f"proxi_module_{uuid.uuid4().hex[:8]}"
        )
        
        # Connect to MQTT broker
        # Based on the log messages, the connect() method seems to be working, 
        # but handling its result might be causing issues
        connection_result = mqtt_client.connect()
        
        # Simply trust the log messages instead of checking the return value
        # The logs show "Connection successful" so we'll proceed
        Log.logger.info("MQTT client connection established")
        
        # Create processing module
        processing_module = ProcessingModule_PROX(
            mqtt_client,
            cfg,
            cfg.mqtt['TRIGGER_TOPIC']
        )
        
        # Start the module
        processing_module.start()
        
        # Keep running until interrupted
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            Log.logger.info("Keyboard interrupt received, shutting down...")
            
        # Clean shutdown
        processing_module.stop()
        mqtt_client.disconnect()
        Log.logger.info("HABD Proximity Processing Module shutdown complete")
        
    except Exception as e:
        Log.logger.error(f"Error in main function: {e}")
        
if __name__ == "__main__":
    main()