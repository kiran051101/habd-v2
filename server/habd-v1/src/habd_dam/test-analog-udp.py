#!/usr/bin/env python3
"""
Ultra-Fast Dual Channel Temperature Server
- Single combined CSV file for both channels
- CH1 = HA_R prefix, CH2 = HA_L prefix
- Queue-based writing for high throughput
- Format: Seq No|Timestamp|Temperature (pipe-delimited)
- MQTT trigger flag publishing
- MQTT CSV filename publishing as JSON on completion
- Fixed: Discards packets received after STOP command
"""

import socket
import struct
import threading
import time
import os
import json
from datetime import datetime
from collections import deque
import logging

try:
    import paho.mqtt.client as mqtt
    MQTT_AVAILABLE = True
except ImportError:
    MQTT_AVAILABLE = False
    logging.warning("paho-mqtt not installed. MQTT features disabled.")

# ================= CONFIGURATION =================
LISTEN_PORT = 5001
MAX_PACKET_SIZE = 2000

CSV_BASE_PATH = "/home/l2m/habd-v1/inpcsv_folder"
CSV_PATH_CH1 = os.path.join(CSV_BASE_PATH, "habd_right")
CSV_PATH_CH2 = os.path.join(CSV_BASE_PATH, "habd_left")

DEBUG_PACKETS = True

# MQTT Configuration
MQTT_ENABLED = True
MQTT_BROKER = "127.0.0.1"
MQTT_PORT = 1883
MQTT_TOPIC_TRIGGER = "habd/trigger_flag_info"
MQTT_TOPIC_LEFT_CSV = "habd/left_csv_file"
MQTT_TOPIC_RIGHT_CSV = "habd/right_csv_file"

# Client control
CLIENT_IP = "192.168.1.159"  # Replace with your rugged board IP
CLIENT_CONTROL_PORT = 5002

# ================= LOGGING =================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s.%(msecs)03d - %(levelname)s - %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger(__name__)

# ================= GLOBALS =================
running = True
mqtt_client = None
acquisition_active = False
acquisition_lock = threading.Lock()
stopping_in_progress = False  # NEW: Track when we're in STOP process

# Store current CSV filenames
current_csv_filename_ch1 = None
current_csv_filename_ch2 = None
csv_filename_lock = threading.Lock()

stats = {
    'ch1_packets': 0,
    'ch2_packets': 0,
    'ch1_samples': 0,
    'ch2_samples': 0,
    'ch1_missed_pkts': 0,
    'ch2_missed_pkts': 0,
    'decode_errors': 0,
    'last_seq_ch1': -1,
    'last_seq_ch2': -1,
    'mqtt_triggers': 0,
    'discarded_after_stop': 0  # NEW: Track discarded packets
}

# Queues for writing - combined queue for both channels
write_queue_ch1 = deque(maxlen=10000)
write_queue_ch2 = deque(maxlen=10000)
lock_ch1 = threading.Lock()
lock_ch2 = threading.Lock()

# ================= CSV WRITER =================
class CombinedCSVWriter:
    def __init__(self, csv_path_ch1, csv_path_ch2):
        self.csv_path_ch1 = csv_path_ch1
        self.csv_path_ch2 = csv_path_ch2
        self.file_ch1 = None
        self.file_ch2 = None
        self.filename_ch1 = None
        self.filename_ch2 = None
        self.count_ch1 = 0
        self.count_ch2 = 0
        self.seq_no_ch1 = 0
        self.seq_no_ch2 = 0
        self.write_buffer_ch1 = []
        self.write_buffer_ch2 = []
        self.buffer_size = 200  # Buffer 200 samples
        
        os.makedirs(csv_path_ch1, exist_ok=True)
        os.makedirs(csv_path_ch2, exist_ok=True)
    
    def create(self, first_timestamp):
        """Create CSV files: HA_R for CH1, HA_L for CH2"""
        dt = datetime.fromtimestamp(first_timestamp)
        timestamp_str = dt.strftime("%Y%m%d%H%M%S")
        
        # CH1 - HA_R (right)
        self.filename_ch1 = os.path.join(
            self.csv_path_ch1,
            "HA_R{}.csv".format(timestamp_str)
        )
        
        # CH2 - HA_L (left)
        self.filename_ch2 = os.path.join(
            self.csv_path_ch2,
            "HA_L{}.csv".format(timestamp_str)
        )
        
        try:
            # Create CH1 file
            self.file_ch1 = open(self.filename_ch1, 'w', buffering=65536)
            self.file_ch1.write("Seq No|Timestamp|Temperature\n")
            self.count_ch1 = 0
            self.seq_no_ch1 = 0
            logger.info("Created CH1 (right): {}".format(os.path.basename(self.filename_ch1)))
            
            # Create CH2 file
            self.file_ch2 = open(self.filename_ch2, 'w', buffering=65536)
            self.file_ch2.write("Seq No|Timestamp|Temperature\n")
            self.count_ch2 = 0
            self.seq_no_ch2 = 0
            logger.info("Created CH2 (left): {}".format(os.path.basename(self.filename_ch2)))
            
            return True
        except Exception as e:
            logger.error("CSV creation failed: {}".format(e))
            return False
    
    def write_sample(self, channel, timestamp, temperature):
        """Buffer sample for writing with pipe delimiter"""
        if channel == 1:
            if not self.file_ch1:
                return False
            try:
                line = "{}|{:.6f}|{:.2f}\n".format(self.seq_no_ch1, timestamp, temperature)
                self.write_buffer_ch1.append(line)
                self.count_ch1 += 1
                self.seq_no_ch1 += 1
                
                if len(self.write_buffer_ch1) >= self.buffer_size:
                    self.file_ch1.writelines(self.write_buffer_ch1)
                    self.write_buffer_ch1 = []
                
                return True
            except Exception as e:
                logger.error("CH1 write error: {}".format(e))
                return False
        
        elif channel == 2:
            if not self.file_ch2:
                return False
            try:
                line = "{}|{:.6f}|{:.2f}\n".format(self.seq_no_ch2, timestamp, temperature)
                self.write_buffer_ch2.append(line)
                self.count_ch2 += 1
                self.seq_no_ch2 += 1
                
                if len(self.write_buffer_ch2) >= self.buffer_size:
                    self.file_ch2.writelines(self.write_buffer_ch2)
                    self.write_buffer_ch2 = []
                
                return True
            except Exception as e:
                logger.error("CH2 write error: {}".format(e))
                return False
    
    def flush(self):
        """Flush both buffers"""
        if self.file_ch1 and self.write_buffer_ch1:
            try:
                self.file_ch1.writelines(self.write_buffer_ch1)
                self.file_ch1.flush()
                self.write_buffer_ch1 = []
            except Exception as e:
                logger.error("CH1 flush error: {}".format(e))
        
        if self.file_ch2 and self.write_buffer_ch2:
            try:
                self.file_ch2.writelines(self.write_buffer_ch2)
                self.file_ch2.flush()
                self.write_buffer_ch2 = []
            except Exception as e:
                logger.error("CH2 flush error: {}".format(e))
    
    def close(self):
        """Close both CSV files and return filenames"""
        filenames = {}
        
        if self.file_ch1:
            self.flush()
            self.file_ch1.close()
            logger.info("CH1 (right): Closed CSV ({} samples)".format(self.count_ch1))
            filenames['ch1'] = self.filename_ch1
            self.file_ch1 = None
        
        if self.file_ch2:
            self.flush()
            self.file_ch2.close()
            logger.info("CH2 (left): Closed CSV ({} samples)".format(self.count_ch2))
            filenames['ch2'] = self.filename_ch2
            self.file_ch2 = None
        
        return filenames

# ================= DECODER =================
def decode_packet(data):
    """Decode packet"""
    try:
        if len(data) < 6:
            logger.warning("Packet too short: {} bytes".format(len(data)))
            stats['decode_errors'] += 1
            return None
        
        seq_no, channel, sample_count = struct.unpack('<IBB', data[:6])
        
        expected_size = 6 + (sample_count * 16)
        
        if len(data) != expected_size:
            logger.warning("Invalid size: {} bytes (expected {} for {} samples)".format(
                len(data), expected_size, sample_count))
            stats['decode_errors'] += 1
            return None
        
        samples = []
        offset = 6
        for i in range(sample_count):
            timestamp, temp = struct.unpack('<dd', data[offset:offset+16])
            samples.append((timestamp, temp))
            offset += 16
        
        return seq_no, channel, samples
        
    except Exception as e:
        logger.error("Decode error: {}".format(e))
        stats['decode_errors'] += 1
        return None

# ================= MQTT FUNCTIONS =================
def publish_csv_filenames_json(filenames):
    """Publish both CSV filenames as JSON to MQTT topics"""
    global mqtt_client
    
    if not mqtt_client or not MQTT_ENABLED:
        logger.warning("MQTT client not available for publishing CSV filenames")
        return
    
    try:
        # Publish CH1 (right) filename
        if 'ch1' in filenames:
            basename_ch1 = os.path.basename(filenames['ch1'])
            json_payload_ch1 = json.dumps({"file_name": basename_ch1})
            result = mqtt_client.publish(MQTT_TOPIC_RIGHT_CSV, json_payload_ch1, qos=1)
            
            if result.rc == mqtt.MQTT_ERR_SUCCESS:
                logger.info("Published JSON to {}: {}".format(MQTT_TOPIC_RIGHT_CSV, json_payload_ch1))
            else:
                logger.error("Failed to publish to {}: rc={}".format(MQTT_TOPIC_RIGHT_CSV, result.rc))
        
        # Publish CH2 (left) filename
        if 'ch2' in filenames:
            basename_ch2 = os.path.basename(filenames['ch2'])
            json_payload_ch2 = json.dumps({"file_name": basename_ch2})
            result = mqtt_client.publish(MQTT_TOPIC_LEFT_CSV, json_payload_ch2, qos=1)
            
            if result.rc == mqtt.MQTT_ERR_SUCCESS:
                logger.info("Published JSON to {}: {}".format(MQTT_TOPIC_LEFT_CSV, json_payload_ch2))
            else:
                logger.error("Failed to publish to {}: rc={}".format(MQTT_TOPIC_LEFT_CSV, result.rc))
                
    except Exception as e:
        logger.error("Error publishing CSV filenames JSON: {}".format(e))

def send_udp_control(command):
    """Send START/STOP command to client via UDP"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(command.encode('utf-8'), (CLIENT_IP, CLIENT_CONTROL_PORT))
        sock.close()
        logger.info("Sent '{}' command to {}:{}".format(
            command, CLIENT_IP, CLIENT_CONTROL_PORT))
        return True
    except Exception as e:
        logger.error("Failed to send UDP control: {}".format(e))
        return False

def on_mqtt_connect(client, userdata, flags, rc):
    """MQTT connection callback"""
    if rc == 0:
        logger.info("MQTT connected successfully")
        client.subscribe(MQTT_TOPIC_TRIGGER, qos=1)
        logger.info("Subscribed to: {}".format(MQTT_TOPIC_TRIGGER))
    else:
        logger.error("MQTT connection failed with code: {}".format(rc))

def on_mqtt_message(client, userdata, msg):
    """MQTT message callback - handles trigger flag"""
    global acquisition_active, stopping_in_progress
    
    try:
        payload = msg.payload.decode('utf-8').strip()
        logger.info("MQTT received: {} = '{}'".format(msg.topic, payload))
        
        # Parse JSON payload
        data = json.loads(payload)
        trigger_state = data.get('trigger_flag', False)
        
        with acquisition_lock:
            if trigger_state and not acquisition_active:
                # Trigger is TRUE - START acquisition
                logger.info("TRIGGER TRUE: Starting data acquisition...")
                stopping_in_progress = False  # Reset stopping flag
                
                if send_udp_control("START"):
                    acquisition_active = True
                    stats['mqtt_triggers'] += 1
                    
                    # Reset stats for new acquisition
                    stats['ch1_packets'] = 0
                    stats['ch2_packets'] = 0
                    stats['ch1_samples'] = 0
                    stats['ch2_samples'] = 0
                    stats['last_seq_ch1'] = -1
                    stats['last_seq_ch2'] = -1
                    stats['discarded_after_stop'] = 0
                    
            elif not trigger_state and acquisition_active:
                # Trigger is FALSE - STOP acquisition
                logger.info("TRIGGER FALSE: Stopping data acquisition...")
                stopping_in_progress = True  # Set stopping flag BEFORE sending STOP
                
                if send_udp_control("STOP"):
                    # Give client time to stop sending (100ms should be enough)
                    time.sleep(0.1)
                    
                    acquisition_active = False
                    logger.info("Acquisition stopped. CSV files will be saved and published.")
                    logger.info("  CH1: {} packets, {} samples".format(
                        stats['ch1_packets'], stats['ch1_samples']))
                    logger.info("  CH2: {} packets, {} samples".format(
                        stats['ch2_packets'], stats['ch2_samples']))
                    
                    if stats['discarded_after_stop'] > 0:
                        logger.info("  Discarded {} late packets after STOP".format(
                            stats['discarded_after_stop']))
                    
    except json.JSONDecodeError as e:
        logger.error("Invalid JSON in MQTT message: {}".format(e))
    except Exception as e:
        logger.error("Error processing MQTT message: {}".format(e))

def init_mqtt():
    """Initialize MQTT client with callbacks"""
    global mqtt_client
    
    if not MQTT_ENABLED or not MQTT_AVAILABLE:
        return None
    
    try:
        client = mqtt.Client()
        client.on_connect = on_mqtt_connect
        client.on_message = on_mqtt_message
        
        client.connect(MQTT_BROKER, MQTT_PORT, 60)
        client.loop_start()
        logger.info("MQTT client started")
        return client
    except Exception as e:
        logger.error("MQTT initialization failed: {}".format(e))
        return None

# ================= COMBINED CSV WRITER THREAD =================
def combined_csv_writer_thread():
    """Single thread for writing both channels to their respective CSV files"""
    global running, acquisition_active, stopping_in_progress
    
    csv_writer = None
    csv_closed = False  # Track if CSV was already closed this session
    
    logger.info("Combined CSV writer started")
    
    while running:
        samples_ch1 = []
        samples_ch2 = []
        
        # Get samples from both queues
        with lock_ch1:
            while write_queue_ch1:
                samples_ch1.append(write_queue_ch1.popleft())
        
        with lock_ch2:
            while write_queue_ch2:
                samples_ch2.append(write_queue_ch2.popleft())
        
        if samples_ch1 or samples_ch2:
            # Only write if we have an active CSV session
            if csv_writer is not None and not csv_closed:
                # Write CH1 samples
                for timestamp, temp in samples_ch1:
                    csv_writer.write_sample(1, timestamp, temp)
                
                # Write CH2 samples
                for timestamp, temp in samples_ch2:
                    csv_writer.write_sample(2, timestamp, temp)
            
            # Create CSV files on first sample if not exists and acquisition is active
            elif csv_writer is None and acquisition_active and not stopping_in_progress:
                first_ts = samples_ch1[0][0] if samples_ch1 else samples_ch2[0][0]
                csv_writer = CombinedCSVWriter(CSV_PATH_CH1, CSV_PATH_CH2)
                csv_writer.create(first_ts)
                csv_closed = False
                
                # Write the samples that triggered creation
                for timestamp, temp in samples_ch1:
                    csv_writer.write_sample(1, timestamp, temp)
                for timestamp, temp in samples_ch2:
                    csv_writer.write_sample(2, timestamp, temp)
        
        # Close CSV when acquisition stops and we haven't closed yet
        if csv_writer is not None and not acquisition_active and not csv_closed:
            logger.info("Acquisition stopped - waiting 500ms for final packets...")
            time.sleep(0.5)  # Wait for any in-flight packets
            
            logger.info("Draining queues before closing CSV files...")
            
            # Drain any remaining samples ONE TIME ONLY
            remaining_ch1 = []
            remaining_ch2 = []
            
            with lock_ch1:
                while write_queue_ch1:
                    remaining_ch1.append(write_queue_ch1.popleft())
            
            with lock_ch2:
                while write_queue_ch2:
                    remaining_ch2.append(write_queue_ch2.popleft())
            
            if remaining_ch1:
                logger.info("Writing {} remaining CH1 samples".format(len(remaining_ch1)))
                for timestamp, temp in remaining_ch1:
                    csv_writer.write_sample(1, timestamp, temp)
            
            if remaining_ch2:
                logger.info("Writing {} remaining CH2 samples".format(len(remaining_ch2)))
                for timestamp, temp in remaining_ch2:
                    csv_writer.write_sample(2, timestamp, temp)
            
            # Close CSV files and get filenames
            filenames = csv_writer.close()
            csv_closed = True  # Mark as closed
            
            if filenames:
                logger.info("CSV files closed successfully")
                
                # Publish both filenames to MQTT
                publish_csv_filenames_json(filenames)
            
            csv_writer = None
        
        # If CSV is closed, discard any new samples (shouldn't happen but safety)
        elif csv_closed and (samples_ch1 or samples_ch2):
            discarded = len(samples_ch1) + len(samples_ch2)
            logger.warning("Discarded {} samples received after CSV close".format(discarded))
        
        time.sleep(0.01)
    
    # Final cleanup on shutdown
    if csv_writer is not None and not csv_closed:
        logger.info("Final cleanup - draining queues...")
        
        remaining_ch1 = []
        remaining_ch2 = []
        
        with lock_ch1:
            while write_queue_ch1:
                remaining_ch1.append(write_queue_ch1.popleft())
        
        with lock_ch2:
            while write_queue_ch2:
                remaining_ch2.append(write_queue_ch2.popleft())
        
        if remaining_ch1:
            logger.info("Writing {} final CH1 samples".format(len(remaining_ch1)))
            for timestamp, temp in remaining_ch1:
                csv_writer.write_sample(1, timestamp, temp)
        
        if remaining_ch2:
            logger.info("Writing {} final CH2 samples".format(len(remaining_ch2)))
            for timestamp, temp in remaining_ch2:
                csv_writer.write_sample(2, timestamp, temp)
        
        filenames = csv_writer.close()
        if filenames:
            publish_csv_filenames_json(filenames)
    
    logger.info("Combined CSV writer stopped")

# ================= UDP RECEIVER =================
def udp_receiver():
    """Receive packets and queue samples for writing"""
    global running, stopping_in_progress
    
    logger.info("UDP receiver starting...")
    
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8*1024*1024)
    sock.bind(('0.0.0.0', LISTEN_PORT))
    sock.settimeout(1.0)
    
    logger.info("Listening on port {}".format(LISTEN_PORT))
    
    last_stats_time = time.time()
    
    while running:
        try:
            data, addr = sock.recvfrom(MAX_PACKET_SIZE)
            
            # CRITICAL: Discard packets if we're stopping or not active
            if stopping_in_progress or not acquisition_active:
                stats['discarded_after_stop'] += 1
                if stats['discarded_after_stop'] % 10 == 1:  # Log every 10th
                    logger.debug("Discarding late packet (total discarded: {})".format(
                        stats['discarded_after_stop']))
                continue
            
            decoded = decode_packet(data)
            if not decoded:
                continue
            
            seq_no, channel, samples = decoded
            
            # Update stats
            if channel == 1:
                stats['ch1_packets'] += 1
                stats['ch1_samples'] += len(samples)
                
                if stats['last_seq_ch1'] >= 0:
                    expected = stats['last_seq_ch1'] + 1
                    if seq_no != expected:
                        missed = seq_no - expected
                        stats['ch1_missed_pkts'] += missed
                        logger.warning("CH1: Missed {} packets".format(missed))
                stats['last_seq_ch1'] = seq_no
                
                # Queue samples for writing
                with lock_ch1:
                    for ts, temp in samples:
                        if len(write_queue_ch1) < write_queue_ch1.maxlen:
                            write_queue_ch1.append((ts, temp))
                
            elif channel == 2:
                stats['ch2_packets'] += 1
                stats['ch2_samples'] += len(samples)
                
                if stats['last_seq_ch2'] >= 0:
                    expected = stats['last_seq_ch2'] + 1
                    if seq_no != expected:
                        missed = seq_no - expected
                        stats['ch2_missed_pkts'] += missed
                        logger.warning("CH2: Missed {} packets".format(missed))
                stats['last_seq_ch2'] = seq_no
                
                # Queue samples for writing
                with lock_ch2:
                    for ts, temp in samples:
                        if len(write_queue_ch2) < write_queue_ch2.maxlen:
                            write_queue_ch2.append((ts, temp))
            
            # Periodic stats
            if time.time() - last_stats_time >= 10:
                logger.info("CH1: {} pkts, {} samples | CH2: {} pkts, {} samples".format(
                    stats['ch1_packets'], stats['ch1_samples'],
                    stats['ch2_packets'], stats['ch2_samples']))
                logger.info("Write queues: CH1={}, CH2={}".format(
                    len(write_queue_ch1), len(write_queue_ch2)))
                last_stats_time = time.time()
            
        except socket.timeout:
            continue
        except Exception as e:
            logger.error("Receiver error: {}".format(e), exc_info=True)
    
    sock.close()
    
    logger.info("\n" + "=" * 60)
    logger.info("FINAL STATISTICS")
    logger.info("=" * 60)
    logger.info("CH1: {} packets, {} samples, {} missed".format(
        stats['ch1_packets'], stats['ch1_samples'], stats['ch1_missed_pkts']))
    logger.info("CH2: {} packets, {} samples, {} missed".format(
        stats['ch2_packets'], stats['ch2_samples'], stats['ch2_missed_pkts']))
    logger.info("Decode errors: {}".format(stats['decode_errors']))
    logger.info("Discarded after STOP: {}".format(stats['discarded_after_stop']))
    logger.info("=" * 60)

# ================= MAIN =================
def main():
    global running, mqtt_client
    
    logger.info("=" * 70)
    logger.info("ULTRA-FAST DUAL CHANNEL TEMPERATURE SERVER (FIXED)")
    logger.info("=" * 70)
    logger.info("Port: {}".format(LISTEN_PORT))
    logger.info("CSV Format: Seq No|Timestamp|Temperature (pipe-delimited)")
    logger.info("Single writer creates both files simultaneously:")
    logger.info("  CH1 (right): {} -> HA_R{{time}}.csv".format(CSV_PATH_CH1))
    logger.info("  CH2 (left): {} -> HA_L{{time}}.csv".format(CSV_PATH_CH2))
    logger.info("Fix: Discards packets received after STOP command")
    
    if MQTT_ENABLED and MQTT_AVAILABLE:
        logger.info("MQTT: Enabled")
        logger.info("  Broker: {}:{}".format(MQTT_BROKER, MQTT_PORT))
        logger.info("  Subscribe: {}".format(MQTT_TOPIC_TRIGGER))
        logger.info("  Publish Left CSV (JSON): {}".format(MQTT_TOPIC_LEFT_CSV))
        logger.info("  Publish Right CSV (JSON): {}".format(MQTT_TOPIC_RIGHT_CSV))
        logger.info("  Client control: {}:{}".format(CLIENT_IP, CLIENT_CONTROL_PORT))
    else:
        logger.info("MQTT: Disabled")
    
    logger.info("=" * 70)
    
    # Initialize MQTT
    if MQTT_ENABLED and MQTT_AVAILABLE:
        mqtt_client = init_mqtt()
        # Give MQTT time to connect
        time.sleep(1)
    
    # Start single combined CSV writer thread
    writer = threading.Thread(target=combined_csv_writer_thread)
    writer.daemon = False
    writer.start()
    
    # Start UDP receiver
    receiver = threading.Thread(target=udp_receiver)
    receiver.daemon = False
    receiver.start()
    
    logger.info("Server started. Press Ctrl+C to stop")
    logger.info("Waiting for MQTT trigger messages...")
    
    try:
        while running:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("\nShutdown requested")
        running = False
    
    receiver.join(timeout=5)
    writer.join(timeout=5)
    
    # Cleanup MQTT
    if mqtt_client:
        mqtt_client.loop_stop()
        mqtt_client.disconnect()
    
    logger.info("Server stopped")

if __name__ == "__main__":
    main()