'''
*****************************************************************************
* File        : habd_dam_acs.py
* Module      : habd_dam
* Version     : 1.0
* Date        : 28/04/2025
* Description : HABD Axle Counter Data Aquisition Module Main Class
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ----------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*****************************************************************************
'''

import socket
import struct
import queue
import threading
import csv
import json
import time
import os
from datetime import datetime
from habd_log import *
from proxi_conf import *
from mqtt_client import *

# Queue to store received data
data_queue = queue.Queue()

class Proximity:
    def __init__(self, mqtt_local_client, cfg):
        self.mqtt_local_client = mqtt_local_client
        self.cfg = cfg
        
        # Configuration values
        self.trigger_topic = cfg.mqtt["TRIGGER_TOPIC"]
        self.status_topic = cfg.mqtt["STATUS_TOPIC"]
        #self.failure_reason_topic = cfg.mqtt["FAILURE_REASON_TOPIC"]
        #self.direction_topic = cfg.mqtt["DIRECTION_TOPIC"]
        self.p1_csv_topic = cfg.mqtt["P1_CSV_TOPIC"]
        self.p2_csv_topic = cfg.mqtt["P2_CSV_TOPIC"]
        self.csv_path = cfg.csv["INPCSV_PATH"]
        
        # Packet format
        self.packet_format = cfg.data["PACKET_FORMAT"]
        self.sample_size = struct.calcsize(self.packet_format)
        
        # State variables
        self.trigger_flag = False
        self.csv_active = False
        self.csv_file_p1 = None
        self.csv_file_p2 = None
        self.csv_writer_p1 = None
        self.csv_writer_p2 = None
        self.last_p2_filename = None
        #self.first_trigger_gpio = cfg.data["FIRST_TRIGGER_GPIO"]
        self.csv_lock = threading.Lock()
        self.shutdown_event = threading.Event()

    def udp_server(self):
        """Receives UDP packets, decodes them, and stores in a queue."""
        server_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        host = self.cfg.network["HOST"]
        port = self.cfg.network["UDP_PORT"]
        buffer_size = self.cfg.data["SAMPLES_PER_INTERVAL"] * self.sample_size
        server_socket.bind((host, port))
        Log.logger.info(f"UDP Server is listening on {host}:{port}")
        
        packet_count = 0  # Track number of packets for logging
        log_interval = self.cfg.debug["LOG_PACKET_INTERVAL"]
        
        while True:
            try:
                packet, addr = server_socket.recvfrom(buffer_size)
                packet_count += 1
                
                # Log packet info periodically
                if packet_count % log_interval == 0:
                    Log.logger.info(f"Received {packet_count} UDP packets, latest size: {len(packet)} bytes")
                
                # Try to decode as UTF-8 string message (control commands)
                try:
                    message = packet.decode("utf-8").strip()
                    Log.logger.info(f"Received control message: {message}")
                    
                    if message == "START":
                        self.start_logging()
                        self.first_trigger_gpio = self.cfg.data["FIRST_TRIGGER_GPIO"]  # Default as configured
                    elif message.startswith("START_GPIO31"):
                        self.start_logging()
                        self.first_trigger_gpio = 31  # Override based on message
                    elif message == "RESUME":
                        # Handle train resumption after temporary stop
                        self.resume_logging()
                    elif message.startswith("STOP"):
                        # Extract SUCCESS or FAILURE status and reason from the message
                        if "SUCCESS" in message:
                            status = "SUCCESS"
                            reason = None
                        elif "FAILURE" in message:
                            status = "FAILURE"
                            # Extract failure reason
                            if "4.6s no" in message or "8s no" in message:
                                reason = "FALSETRIG"
                            elif "5min no activity" in message or "train stopped for extended period" in message:
                                reason = "UNPROC<2KMPH"
                            else:
                                reason = "FALSETRIG"  # Default for unspecified failure
                        else:
                            status = "UNKNOWN"
                            reason = None
                        
                        Log.logger.info(f"Received STOP message with status: {status}, reason: {reason}")
                        self.stop_logging(status, reason)
                        
                        # Reset packet count after STOP
                        packet_count = 0
                        
                    else:
                        Log.logger.warning(f"Unknown text message received: {message}")
                
                except UnicodeDecodeError:
                    # Not a string message, process as binary data if trigger is active
                    if self.trigger_flag:
                        self.process_binary_data(packet)
                    else:
                        if packet_count % 1000 == 0:  # Log less frequently
                            Log.logger.debug("Received binary data but trigger is not active, ignoring...")

            except Exception as e:
                Log.logger.critical(f"UDP Server Error: {e}")
                time.sleep(0.1)  # Brief pause to prevent error flood

    def resume_logging(self):
        """Handles RESUME command: reopens CSV files if they were closed."""
        Log.logger.info("Train resumed movement after temporary stop")
        
        # If the trigger flag is already true, we're still logging
        if self.trigger_flag:
            Log.logger.info("Already logging - continuing with existing CSV files")
            return
            
        # If we get here, we need to reopen the CSV files
        if not self.csv_active and self.last_p2_filename:
            try:
                # Extract timestamp from the last P2 filename
                timestamp = self.last_p2_filename.split('_')[1].split('.')[0]
                
                # Create filenames using the same timestamp
                p1_filename = f"P1_{timestamp}.csv"
                p2_filename = f"P2_{timestamp}.csv"
                
                # Create full paths
                p1_full_path = f"{self.csv_path}/{p1_filename}"
                p2_full_path = f"{self.csv_path}/{p2_filename}"
                
                # Open P1 CSV file in append mode
                self.csv_file_p1 = open(p1_full_path, mode="a", newline="")
                self.csv_writer_p1 = csv.writer(self.csv_file_p1)
                
                # Open P2 CSV file in append mode
                self.csv_file_p2 = open(p2_full_path, mode="a", newline="")
                self.csv_writer_p2 = csv.writer(self.csv_file_p2)
                
                self.csv_active = True
                self.trigger_flag = True
                Log.logger.info(f"Reopened CSV files for append: {p1_full_path} & {p2_full_path}")
                
                # Publish MQTT message
                self.mqtt_local_client.pub(self.trigger_topic, json.dumps({"trigger_flag": True}))
                Log.logger.info("Published MQTT message: {'trigger_flag': true}")
                
            except Exception as e:
                Log.logger.error(f"Error reopening CSV files: {e}")
        else:
            Log.logger.warning("Cannot resume logging - no previous CSV files found")           

    def process_binary_data(self, packet):
        """Process binary data packet containing GPIO readings."""
        # Track how many samples were processed
        samples_processed = 0
        
        for i in range(0, len(packet), self.sample_size):
            sample = packet[i:i+self.sample_size]
            if len(sample) == self.sample_size:
                try:
                    # Unpack according to the format from config
                    epoch_time, gpio_55, gpio_31 = struct.unpack(self.packet_format, sample)
                    
                    # Put data in queue
                    data_queue.put((epoch_time, gpio_55, gpio_31))
                    samples_processed += 1
                    
                    # Detailed logging only for debug
                    Log.logger.debug(f"Unpacked sample: Time={epoch_time}, GPIO_55={gpio_55}, GPIO_31={gpio_31}")
                    
                except struct.error as e:
                    Log.logger.error(f"Error unpacking sample: {e}")
        
        # Log summary of processed samples
        if samples_processed > 0:
            Log.logger.info(f"Processed {samples_processed} samples, queue size: {data_queue.qsize()}")
    
    def start_logging(self):
        """Handles START command: enables logging and creates CSV files."""
        if not self.trigger_flag:
            self.trigger_flag = True
            timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            
            # Create filenames
            p1_filename = f"P1_{timestamp}.csv"
            self.last_p2_filename = f"P2_{timestamp}.csv"  # Store P2 filename
            
            # Create full paths
            p1_full_path = f"{self.csv_path}/{p1_filename}"
            p2_full_path = f"{self.csv_path}/{self.last_p2_filename}"
            
            try:
                # Ensure directory exists
                os.makedirs(self.csv_path, exist_ok=True)
                
                # Open P1 CSV file
                self.csv_file_p1 = open(p1_full_path, mode="w", newline="")
                self.csv_writer_p1 = csv.writer(self.csv_file_p1)
                self.csv_writer_p1.writerow(self.cfg.csv["P1_HEADER"])  # CSV Header from config
                
                # Open P2 CSV file
                self.csv_file_p2 = open(p2_full_path, mode="w", newline="")
                self.csv_writer_p2 = csv.writer(self.csv_file_p2)
                self.csv_writer_p2.writerow(self.cfg.csv["P2_HEADER"])  # CSV Header from config
                
                self.csv_active = True
                Log.logger.info(f"Created CSV files: {p1_full_path} & {p2_full_path}")
                
                # Publish MQTT message
                self.mqtt_local_client.pub(self.trigger_topic, json.dumps({"trigger_flag": True}))
                Log.logger.info("Published MQTT message: {'trigger_flag': true}")
                
            except Exception as e:
                Log.logger.error(f"Error creating CSV files: {e}")
                # Clean up any partially created files
                if self.csv_file_p1:
                    self.csv_file_p1.close()
                    self.csv_file_p1 = None
                if self.csv_file_p2:
                    self.csv_file_p2.close()
                    self.csv_file_p2 = None
                self.trigger_flag = False

    def stop_logging(self, status="UNKNOWN", reason=None):
        """Handles STOP command: disables logging and closes CSV files."""
        if self.trigger_flag:
            self.trigger_flag = False
            
            # Signal to the writer thread that we're shutting down
            self.shutdown_event.set()
            
            # Give the writer thread a moment to finish current operations
            time.sleep(0.2)
            
            # Then acquire the lock before closing files
            with self.csv_lock:
                if self.csv_file_p1:
                    self.csv_file_p1.close()
                    self.csv_file_p1 = None
                    Log.logger.info("Closed CSV file: P1")
                if self.csv_file_p2:
                    self.csv_file_p2.close()
                    self.csv_file_p2 = None
                    Log.logger.info("Closed CSV file: P2")

            self.csv_active = False
            
            # Reset shutdown event for future use
            self.shutdown_event.clear()

            # Publish MQTT message for trigger flag
            self.mqtt_local_client.pub(self.trigger_topic, json.dumps({"trigger_flag": False}))
            Log.logger.info("Published MQTT message: {'trigger_flag': false}")
            
            # Publish status to a status topic
            self.mqtt_local_client.pub(self.status_topic, json.dumps({"status": status}))
            Log.logger.info(f"Published status to {self.status_topic}: {status}")
            
            '''# Publish failure reason if applicable
            if status == "FAILURE" and reason:
                self.mqtt_local_client.pub(self.failure_reason_topic, json.dumps({"reason": reason}))
                Log.logger.info(f"Published failure reason to {self.failure_reason_topic}: {reason}")

            # Publish which GPIO triggered first (direction information)
            if self.first_trigger_gpio:
                self.mqtt_local_client.pub(self.direction_topic, json.dumps({"first_trigger": self.first_trigger_gpio}))
                Log.logger.info(f"Published first trigger GPIO: {self.first_trigger_gpio}")
                self.first_trigger_gpio = self.cfg.data["FIRST_TRIGGER_GPIO"]  # Reset for next train'''

            # Publish CSV filenames to separate MQTT topics
            if self.last_p2_filename:
                p1_filename = self.last_p2_filename.replace("P2_", "P1_")  # Generate P1 filename
                self.mqtt_local_client.pub(self.p1_csv_topic, json.dumps({"csv_file": p1_filename}))
                self.mqtt_local_client.pub(self.p2_csv_topic, json.dumps({"csv_file": self.last_p2_filename}))

                Log.logger.info(f"Published P1 CSV filename to {self.p1_csv_topic}: {p1_filename}")
                Log.logger.info(f"Published P2 CSV filename to {self.p2_csv_topic}: {self.last_p2_filename}")

    def write_to_csv(self):
        """Continuously reads from the queue and writes data to CSV."""
        writer_sleep = self.cfg.processing["CSV_WRITER_SLEEP"]
        writer_timeout = self.cfg.processing["CSV_WRITER_TIMEOUT"]
        queue_log_interval = self.cfg.debug["LOG_QUEUE_INTERVAL"]
            
        while True:
            try:
                # Check if shutdown is requested
                if self.shutdown_event.is_set():
                    Log.logger.info("CSV writer detected shutdown request - stopping write operations")
                    time.sleep(0.2)  # Brief pause
                    continue
                    
                # Add a short sleep to prevent high CPU usage
                if data_queue.empty():
                    time.sleep(writer_sleep)
                    continue
                    
                if self.csv_active:
                    try:
                        # Get data from queue with a timeout
                        epoch_time, gpio_55, gpio_31 = data_queue.get(timeout=writer_timeout)
                        
                        # Acquire lock before writing to files
                        with self.csv_lock:
                            # Only write if files are still open
                            if self.csv_writer_p1 and self.csv_file_p1 and not self.csv_file_p1.closed:
                                self.csv_writer_p1.writerow([epoch_time, gpio_55])
                                self.csv_file_p1.flush()  # Ensure data is written immediately
                                Log.logger.debug(f"Written to P1 CSV: Time={epoch_time}, GPIO_55={gpio_55}")
                            
                            if self.csv_writer_p2 and self.csv_file_p2 and not self.csv_file_p2.closed:
                                self.csv_writer_p2.writerow([epoch_time, gpio_31])
                                self.csv_file_p2.flush()  # Ensure data is written immediately
                                Log.logger.debug(f"Written to P2 CSV: Time={epoch_time}, GPIO_31={gpio_31}")
                            
                        # Log less frequently to avoid filling logs
                        if data_queue.qsize() % queue_log_interval == 0:
                            Log.logger.info(f"Queue size: {data_queue.qsize()}, Written to CSV: Time={epoch_time}")
                            
                    except queue.Empty:
                        # This is normal, just continue
                        pass
                    except Exception as e:
                        Log.logger.error(f"Error writing to CSV: {e}")
                else:
                    # If CSV writing is not active, still consume items from the queue
                    # to prevent memory buildup when we're not recording
                    if not data_queue.empty():
                        data_queue.get(timeout=writer_timeout)
                    time.sleep(writer_sleep * 10)  # Sleep longer when not actively writing
                        
            except Exception as general_error:
                Log.logger.error(f"General error in write_to_csv: {general_error}")
                time.sleep(0.5)  # Sleep on error to prevent rapid error loops

    def mqtt_trigger_callback(self, client, userdata, message):
        """Handles incoming MQTT messages to update the trigger flag."""
        try:
            payload = json.loads(message.payload.decode("utf-8"))

            if isinstance(payload, dict) and 'trigger_flag' in payload:
                trigger_value = payload['trigger_flag']
                Log.logger.info(f"Processing MQTT trigger_flag: {trigger_value}")

                if trigger_value and not self.trigger_flag:
                    self.start_logging()
                elif not trigger_value and self.trigger_flag:
                    self.stop_logging()

            else:
                Log.logger.warning(f"Invalid MQTT payload: {payload}")

        except Exception as e:
            Log.logger.critical(f"Error in MQTT trigger callback: {e}")


if __name__ == "__main__":
    my_log = Log('dam', 'pr')
    cfg = ConfRead()
    cfg.read_cfg('/home/l2m/habd-v1/config/proxi.conf')

    Log.logger.info("======================================================================")
    Log.logger.info(f"START OF PROXIMITY DAM : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    Log.logger.info("======================================================================")
    Log.logger.info(f"DP: {cfg.dp}")
    Log.logger.info(f"LOCAL MSG BROKER: {cfg.lmb}")

    try:
        mqtt_local_client = MqttClient(
            cfg.lmb["BROKER_IP_ADDRESS"], 
            cfg.lmb["PORT"], 
            cfg.lmb["USERNAME"], 
            cfg.lmb["PASSWORD"]
        )
        mqtt_local_client.connect()

        proximity = Proximity(mqtt_local_client, cfg)

        # Subscribe to MQTT topic (commented out for now)
        #mqtt_local_client.sub(cfg.mqtt["TRIGGER_TOPIC"], proximity.mqtt_trigger_callback)

    except Exception as ex:
        Log.logger.critical(f"MQTT connection error: {ex}")

    # Start UDP Server in a separate thread
    udp_thread = threading.Thread(target=proximity.udp_server, daemon=True)
    udp_thread.start()

    # Start CSV Writing Thread
    csv_thread = threading.Thread(target=proximity.write_to_csv, daemon=True)
    csv_thread.start()

    # Keep the main thread alive
    try:
        udp_thread.join()
        csv_thread.join()
    except KeyboardInterrupt:
        Log.logger.info("Application terminated by user")
    except Exception as e:
        Log.logger.critical(f"Application terminated due to error: {e}")