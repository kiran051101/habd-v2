'''
*****************************************************************************
* File        : habd_dam_right.py
* Module      : habd_dam
* Version     : 1.0
* Date        : 28/04/2025
* Description : HABD Right Temperature (RT) Data Acquisition Module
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
import threading
import queue
import json
import time
from datetime import datetime
import logging
from DAMCsv_right import *
from habd_log import *
from habd_conf_right import *
from mqtt_client import *

reconnect_duration = 5
udp_connected = False  # Global flag to track connection status
udp_established = False  # Tracks if the connection was ever established
lock = threading.Lock()  # To avoid multiple threads trying to reconnect
last_received_time = time.time()  # Initialize last received time

def process_packet(packet_data, packet_format):
    """Unpack and process the received packet."""
    try:
        unpacked_data = struct.unpack(packet_format, packet_data)
        seq_no = unpacked_data[0]
        timestamp = unpacked_data[1]
        temperature_data = unpacked_data[2:]
        return seq_no, timestamp, temperature_data
    except struct.error as e:
        Log.logger.error(f"Error unpacking packet: {e}")
        return None

def receive_packets(data_queue, bb_ip, listen_port, packet_format, max_packet_size):
    """Receive and process UDP packets with automatic reconnection detection."""
    global udp_connected, udp_established, last_received_time

    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(('0.0.0.0', listen_port))

                with lock:
                    udp_connected = True
                    udp_established = True  # At least one successful connection was established
                    last_received_time = time.time()  # Mark time of first connection
                    Log.logger.info(f"UDP: ***** UDP connection established on {bb_ip}:{listen_port} *****")

                while True:
                    sock.settimeout(10)  # Set timeout for receiving data
                    try:
                        packet_data, addr = sock.recvfrom(max_packet_size)
                        last_received_time = time.time()  # Update last received time

                        if len(packet_data) != max_packet_size:
                            Log.logger.warning(f"UDP: Incomplete UDP packet received from {addr}. Ignoring")
                            continue

                        # Process packet
                        processed_packet = process_packet(packet_data, packet_format)
                        if processed_packet is None:
                            continue

                        data_queue.put(processed_packet)

                    except socket.timeout:
                        raise ConnectionError("UDP: UDP receive timeout")  # Force disconnection handling

        except Exception as e:
            with lock:
                if udp_connected:  # Only log disconnection if we were previously connected
                    Log.logger.warning(f"UDP: ***** UDP connection lost. Retrying to connect *****")
                udp_connected = False  # Mark as disconnected

            time.sleep(5)  # Wait before retrying

def monitor_udp_connection(bb_ip, bb_listen_port):
    """Monitor UDP connection status by checking last received time."""
    global udp_connected, udp_established, last_received_time

    while True:
        if udp_established and time.time() - last_received_time > 10:
            if udp_connected:  # Log only if previously connected
                Log.logger.warning("UDP: ***** UDP connection lost due to inactivity. Initiated reconnect thread *****")
            udp_connected = False

            # Restart the receiver thread
            threading.Thread(
                target=receive_packets,
                args=(data_queue, bb_ip, bb_listen_port, packet_format, max_packet_size),
                daemon=True
            ).start()

        time.sleep(reconnect_duration)  # Check connection status every 5 seconds


class DataProcessingThread(threading.Thread):
    def __init__(self, data_queue, csv_writer, mqtt_local_client, mqtt_remote_client, cfg):
        super().__init__()
        self.data_queue = data_queue
        self.csv_writer = csv_writer
        self.running = True
        self.mqtt_local_client = mqtt_local_client
        self.mqtt_remote_client = mqtt_remote_client
        self.trigger_flag = False
        self.last_timestamp = None
        self.csv_filename = None
        self.dpu_id = cfg.dp["DPU_ID"]
        self.dpu_ip = cfg.dp["DPU_IP"]
        self.udp_port = cfg.network["UDP_PORT"]
        self.csv_active = False  # Flag to track active CSV writing
        self.csv_lock = threading.Lock()  # Add a lock for CSV operations
        self.current_queue_data = queue.Queue()  # Queue to store data during active trigger
        self.in_transition = False  # Flag to track transition state

    def set_trigger_flag(self, flag):
        """Set the trigger flag."""
        self.trigger_flag = flag
        Log.logger.info(f"Trigger flag set to: {self.trigger_flag}")

    def send_udp_message(self, message):
        """Send a UDP message (START/STOP) to BB."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.sendto(message.encode(), (self.dpu_ip, self.udp_port))
                Log.logger.info(f"Sent {message} message to BB.")
        except Exception as e:
            Log.logger.error(f"Error sending UDP {message} message: {e}")

    def mqtt_trigger_callback(self, client, userdata, message):
        """Handle incoming MQTT messages to update the trigger flag."""
        try:
            payload = json.loads(message.payload.decode("utf-8"))

            if isinstance(payload, dict) and 'trigger_flag' in payload:
                trigger_value = payload['trigger_flag']
                Log.logger.info(f"Processing trigger_flag: {trigger_value}")

                # Set the transition flag to prevent race conditions
                self.in_transition = True

                if trigger_value and not self.trigger_flag:
                    # Transition from FALSE to TRUE - Start recording
                    self.set_trigger_flag(True)
                    self.send_udp_message("START")
                    
                    # Create a new CSV file and mark as active
                    with self.csv_lock:
                        if self.csv_writer:
                            self.csv_writer.create_csv()
                            self.csv_active = True
                            Log.logger.info(f"Created new CSV file for trigger: {self.csv_writer.csv_file}")
                
                elif not trigger_value and self.trigger_flag:
                    # Transition from TRUE to FALSE - Stop recording
                    self.set_trigger_flag(False)
                    self.send_udp_message("STOP")
                    
                    # Drain the queue and then close the CSV
                    self._drain_queue_and_close_csv()

                # Reset the transition flag
                self.in_transition = False

            else:
                Log.logger.warning(f"Invalid MQTT payload: {payload}")

        except Exception as e:
            Log.logger.critical(f"Error in MQTT trigger callback: {e}")
            self.in_transition = False

    def _drain_queue_and_close_csv(self):
        """Drain any pending data from the queue and close the CSV file."""
        Log.logger.info("Draining queue before closing CSV...")
        
        # Process any remaining data in the queue
        try:
            # Set a reasonable timeout for draining
            drain_timeout = time.time() + 2.0  # 2 seconds to drain
            
            while time.time() < drain_timeout:
                try:
                    # Get data without waiting too long
                    packet_data = self.data_queue.get(timeout=0.1)
                    if packet_data is None:
                        continue
                    
                    # Process this data but don't write to CSV
                    seq_no, timestamp, temperature_data = packet_data
                    Log.logger.debug(f"Draining data: Seq No: {seq_no}, Timestamp: {timestamp:.6f}")
                    
                except queue.Empty:
                    # If queue is empty, we're done draining
                    break
        
        except Exception as e:
            Log.logger.error(f"Error draining queue: {e}")
        
        # Now close the CSV file
        with self.csv_lock:
            if self.csv_writer and self.csv_active:
                self.csv_filename = self.csv_writer.close_csv()
                if self.csv_filename:
                    json_payload = json.dumps({"file_name": self.csv_filename})
                    self.mqtt_local_client.pub(cfg.mqtt["CSV_TOPIC"], json_payload)
                    Log.logger.info(f"Published JSON filename payload: {json_payload}")
                
                self.csv_active = False  # Ensure no new CSV is created
                Log.logger.info("CSV file closed successfully after draining queue")

    def run(self):
        while self.running:
            try:
                # Use a short timeout to be responsive to shutdown requests
                try:
                    packet_data = self.data_queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                
                if packet_data is None:
                    continue

                seq_no, timestamp, temperature_data = packet_data
                
                # Log new sequence only if timestamp changes
                if self.last_timestamp != timestamp:
                    self.last_timestamp = timestamp
                    Log.logger.debug(f"New Sequence Detected: Seq No: {seq_no}, Timestamp: {timestamp:.6f}")

                # Only write data if trigger is active and not in transition
                if self.trigger_flag and not self.in_transition:
                    with self.csv_lock:
                        if self.csv_active and self.csv_writer:
                            # Make sure CSV file is created
                            if not self.csv_writer.csv_file_ptr:
                                self.csv_writer.create_csv()
                                Log.logger.info(f"Created CSV file on demand: {self.csv_writer.csv_file}")
                            
                            # Write temperature data with incremented timestamps
                            for i, temp in enumerate(temperature_data):
                                incremented_timestamp = self.last_timestamp + (i * 0.001)
                                self.csv_writer.write_data(seq_no, incremented_timestamp, temp)
                                Log.logger.debug(f"Seq No: {seq_no}, Timestamp: {incremented_timestamp:.6f}, Temp: {temp:.1f}")

            except Exception as e:
                Log.logger.error(f"Error in processing thread: {e}")

    def stop(self):
        self.running = False
        # Ensure CSV file is closed
        with self.csv_lock:
            if self.csv_active and self.csv_writer:
                self.csv_writer.close_csv()
                self.csv_active = False


if __name__ == "__main__":
    my_log = Log('dam', 'rht')
    cfg = ConfRead()
    cfg.read_cfg('/home/l2m/habd-v1/config/habd-right.conf')

    Log.logger.info("======================================================================")
    Log.logger.info(f"START OF HABD DAM (RIGHT) : {datetime.now()}")
    Log.logger.info("======================================================================")
    Log.logger.info("DP:{}".format(cfg.dp))
    Log.logger.info("LOCAL MSG BROKER:{}".format(cfg.lmb))
    Log.logger.info("REMOTE MSG BROKER:{}".format(cfg.rmb))

    udp_port = cfg.network["UDP_PORT"]
    bb_listen_port = cfg.network["BB_LISTEN_PORT"]
    bb_ip = cfg.network["BB_IP"]
    max_packet_size = cfg.data["MAX_PACKET_SIZE"]
    samples_per_interval = cfg.data["SAMPLES_PER_INTERVAL"]
    trigger_topic = cfg.mqtt["TRIGGER_TOPIC"]
    csv_path = cfg.csv["INPCSV_PATH"]

    packet_format = f"<Id{'f' * samples_per_interval}"
    data_queue = queue.Queue()

    udp_connected = False  # Global flag for UDP status

    try:
        csv_writer = DAMCsv(csv_path=csv_path)

        mqtt_local_client = MqttClient(cfg.lmb["BROKER_IP_ADDRESS"], cfg.lmb["PORT"], cfg.lmb["USERNAME"], cfg.lmb["PASSWORD"])
        mqtt_local_client.connect()

        mqtt_remote_client = MqttClient(cfg.rmb["BROKER_IP_ADDRESS"], cfg.rmb["PORT"], cfg.rmb["USERNAME"], cfg.rmb["PASSWORD"])
        mqtt_remote_client.connect()

        processing_thread = DataProcessingThread(data_queue, csv_writer, mqtt_local_client, mqtt_remote_client, cfg)
        processing_thread.start()

        mqtt_remote_client.sub(trigger_topic, processing_thread.mqtt_trigger_callback)

        threading.Thread(target=monitor_udp_connection, args=(bb_ip, bb_listen_port), daemon=True).start()

        receive_packets(data_queue, bb_ip, bb_listen_port, packet_format, max_packet_size)

    except Exception as ex:
        Log.logger.critical(f"MQTT connection error: {ex}")

    finally:
        if 'processing_thread' in locals() and processing_thread.is_alive():
            processing_thread.stop()
            processing_thread.join()