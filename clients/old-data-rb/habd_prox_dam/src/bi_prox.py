import sys
import socket
import mraa
import time
import struct
import threading
from habd_log import *

# Server details
SERVER_IP = "192.168.1.20"
SERVER_PORT = 5005

# Configuration
BUFFER_SIZE = 100   # Store 100 samples
SAMPLE_INTERVAL = 0.001  # 1ms sampling rate
SEND_INTERVAL = 0.1  # Send every 100ms

# Timeout configurations
AXLE_DETECTION_INTERVAL = 0.05  # 50ms debounce time for axle detection
NO_NEW_AXLE_TIMEOUT = 15.0  # 15 seconds with no new axles = train passed
TEMP_STOP_TIMEOUT = 300.0  # 5 minutes for temporary stop timeout

sys.path.insert(1, "/home/root/habd_prox_dam/src/common")

class PMM_GPIO:
    def __init__(self, gpio_nums):
        self.gpios = {num: mraa.Gpio(num) for num in gpio_nums}
        for gpio in self.gpios.values():
            gpio.dir(mraa.DIR_IN)
        self.buffer = []  # Buffer to store samples
        self.lock = threading.Lock()  # Thread safety
        self.client_socket = self.create_socket()  # Initialize UDP socket
        
        # Counters for axle detection
        self.axle_count_55 = 0
        self.axle_count_31 = 0
        
        # State variables for detecting groups of 1s (axles)
        self.gpio_55_state = 0  # Current state of GPIO 55
        self.gpio_31_state = 0  # Current state of GPIO 31
        self.last_gpio_55_change = 0  # Time of last state change
        self.last_gpio_31_change = 0  # Time of last state change
        
        # Additional variables for improved false trigger detection
        self.last_gpio_55_time = None  # Time of last '1' on GPIO 55
        self.last_gpio_31_time = None  # Time of last '1' on GPIO 31
        self.gpio_55_received = False  # Flag indicating GPIO 55 has received a '1'
        self.gpio_31_received = False  # Flag indicating GPIO 31 has received a '1'
        self.first_trigger_sensor = None  # Which sensor triggered first (55 or 31)
        
        # Train detection and timing
        self.train_detected = False
        self.last_axle_time = None
        self.first_sensor_triggered = None
        self.temp_stop_start_time = None
        self.in_temp_stop_state = False
        
        # Flags for sending messages
        self.start_sent = False
        
    def create_socket(self):
        """Creates and returns a new UDP socket."""
        while True:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                Log.logger.info("UDP socket created successfully")
                return sock
            except Exception as e:
                Log.logger.warning("Socket creation failed: %s", str(e))
                time.sleep(1)  # Retry after 1 second

    def send_udp_message(self, message):
        """Send a simple UDP message."""
        try:
            self.client_socket.sendto(message.encode(), (SERVER_IP, SERVER_PORT))
            Log.logger.info("Sent UDP message: %s", message)
        except Exception as e:
            Log.logger.warning("Failed to send UDP message: %s", str(e))
            # Try to recreate socket on failure
            self.client_socket = self.create_socket()

    def detect_axle(self, current_gpio_55, current_gpio_31, current_time):
        """
        Detect axles by identifying rising edges (0->1).
        System now activates regardless of which sensor is triggered first.
        Also handles cases where train stops with sensors in high state.
        """
        # Track when each GPIO gets a '1' - important for stuck-on detection
        if current_gpio_55 == 1:
            # Only update last time if not already in high state
            if self.gpio_55_state == 0 or self.last_gpio_55_time is None:
                self.last_gpio_55_time = current_time
            self.gpio_55_received = True
            
        if current_gpio_31 == 1:
            # Only update last time if not already in high state
            if self.gpio_31_state == 0 or self.last_gpio_31_time is None:
                self.last_gpio_31_time = current_time
            self.gpio_31_received = True
            
        # Track the first sensor that triggered
        if not self.first_trigger_sensor:
            if current_gpio_55 == 1:
                self.first_trigger_sensor = 55
            elif current_gpio_31 == 1:
                self.first_trigger_sensor = 31
        
        # For GPIO 55
        if current_gpio_55 != self.gpio_55_state:
            self.gpio_55_state = current_gpio_55
            self.last_gpio_55_change = current_time
            
            # Rising edge (0->1) detection for GPIO 55
            if current_gpio_55 == 1:
                # If no train detected yet, this is the first trigger
                if not self.train_detected:
                    self.train_detected = True
                    self.first_sensor_triggered = 55
                    Log.logger.info("Train first detected by GPIO 55 - System activated")
                    self.send_udp_message("START")
                    self.start_sent = True
                
                # Count axles regardless of which sensor triggered first
                self.axle_count_55 += 1
                Log.logger.info("GPIO 55 axle detected! Count: %s", self.axle_count_55)
                self.last_axle_time = current_time
                
                # If we were in a temporary stop state, resume
                if self.in_temp_stop_state:
                    self.in_temp_stop_state = False
                    self.temp_stop_start_time = None
                    self.send_udp_message("RESUME (GPIO 55 axle detected after temporary stop)")
                    Log.logger.warning("Train resumed after temporary stop")
        
        # For GPIO 31
        if current_gpio_31 != self.gpio_31_state:
            self.gpio_31_state = current_gpio_31
            self.last_gpio_31_change = current_time
            
            # Rising edge (0->1) detection for GPIO 31
            if current_gpio_31 == 1:
                # If no train detected yet, this is the first trigger
                if not self.train_detected:
                    self.train_detected = True
                    self.first_sensor_triggered = 31
                    Log.logger.info("Train first detected by GPIO 31 - System activated")
                    self.send_udp_message("START")
                    self.start_sent = True
                
                # Count axles regardless of which sensor triggered first
                self.axle_count_31 += 1
                Log.logger.info("GPIO 31 axle detected! Count: %s", self.axle_count_31)
                self.last_axle_time = current_time
                
                # If we were in a temporary stop state, resume
                if self.in_temp_stop_state:
                    self.in_temp_stop_state = False
                    self.temp_stop_start_time = None
                    self.send_udp_message("RESUME (GPIO 31 axle detected after temporary stop)")
                    Log.logger.warning("Train resumed after temporary stop")

    def read_gpios(self):
        """Read GPIO values, store them in buffer, and process axle counts."""
        epoch_time = time.time()  # Current epoch time
        gpio_55 = self.gpios[55].read()
        gpio_31 = self.gpios[31].read()
        # Pack sample (8 bytes epoch time + 1 byte GPIO 55 + 1 byte GPIO 31)
        sample = struct.pack("dBB", epoch_time, gpio_55, gpio_31)
        
        with self.lock:
            self.buffer.append(sample)  # Store in buffer
            
        # Process axle detection with current GPIO values
        self.detect_axle(gpio_55, gpio_31, epoch_time)
        
        # Process train completion if system is active (either sensor triggered first)
        if self.train_detected and gpio_55 == 0 and gpio_31 == 0:
            # If last axle was detected more than NO_NEW_AXLE_TIMEOUT seconds ago
            if self.last_axle_time and (epoch_time - self.last_axle_time > NO_NEW_AXLE_TIMEOUT):
                # And we're not in a temporary stop state yet
                if not self.in_temp_stop_state:
                    # Check if counts match
                    if self.axle_count_55 == self.axle_count_31 and self.axle_count_55 > 0:
                        # Successful train passing with matching axle counts
                        Log.logger.info("=== TRAIN PASSING COMPLETE ===")
                        Log.logger.warning("FINAL AXLE COUNTS: GPIO 55 = %s, GPIO 31 = %s", self.axle_count_55, self.axle_count_31)
                        Log.logger.info("=== SENDING STOP SUCCESS ===")
                        self.send_udp_message("STOP SUCCESS (Complete train passed: %s axles counted on both sensors)" % self.axle_count_55)
                        self.reset_state()
                    else:
                        # Counts don't match - might be a temporary stop
                        Log.logger.warning("Axle count mismatch: GPIO 55 = %s, GPIO 31 = %s", self.axle_count_55, self.axle_count_31)
                        Log.logger.warning("Potential temporary stop detected, waiting for train to resume...")
                        self.in_temp_stop_state = True
                        self.temp_stop_start_time = epoch_time
                        self.send_udp_message("TEMP STOP (Axle mismatch: GPIO 55 = %s, GPIO 31 = %s)" % (self.axle_count_55, self.axle_count_31))

    def stop_conditions_check(self):
        """Check the STOP conditions and send the STOP message if met."""
        while True:
            time.sleep(0.5)  # Check more frequently (0.5s instead of 1s)
            if not self.start_sent:
                 continue  # Skip checking if START hasn't been sent
            current_time = time.time()
            
            # Check false trigger conditions based on which sensor triggered first
            if self.first_trigger_sensor:
                second_sensor = 31 if self.first_trigger_sensor == 55 else 55
                first_sensor_time = self.last_gpio_55_time if self.first_trigger_sensor == 55 else self.last_gpio_31_time
                second_sensor_received = self.gpio_31_received if self.first_trigger_sensor == 55 else self.gpio_55_received
                
                # Condition 1: No '1' in first sensor for more than 4.6 sec (false trigger)
                if (first_sensor_time and 
                    current_time - first_sensor_time > 4.6 and
                    self.gpios[self.first_trigger_sensor].read() == 0):
                    
                    # Only apply if second sensor has not been activated yet
                    if not second_sensor_received:
                        self.send_udp_message("STOP FAILURE (4.6s no further activity on GPIO %s - likely false trigger)" % self.first_trigger_sensor)
                        self.reset_state()
                        continue
                
                # Condition 2: First sensor got 1, but second sensor never got 1 within 8 sec
                if (first_sensor_time and 
                    not second_sensor_received and 
                    current_time - first_sensor_time > 8.0 and
                    self.gpios[self.first_trigger_sensor].read() == 0):
                    
                    self.send_udp_message("STOP FAILURE (8s no GPIO %s after GPIO %s - likely not a train)" % (second_sensor, self.first_trigger_sensor))
                    self.reset_state()
                    continue

    def check_timeouts(self):
        """Check timeouts and handle train state transitions."""
        while True:
            time.sleep(1)  # Check every second
            
            if not self.train_detected:
                continue  # Nothing to check if no train is detected
            
            current_time = time.time()
            
            # Check for sensor stuck in high state (train stopped directly on sensor)
            if self.train_detected and not self.in_temp_stop_state:
                # Check GPIO 55 - if it has been high continuously for more than 20 seconds
                if (self.gpio_55_state == 1 and 
                    self.last_gpio_55_time is not None and 
                    current_time - self.last_gpio_55_time > 20.0):
                    Log.logger.warning("=== GPIO 55 STUCK IN HIGH STATE ===")
                    Log.logger.warning("Sensor has been continuously high for %ss", int(current_time - self.last_gpio_55_time))
                    Log.logger.warning("Train likely stopped on sensor")
                    Log.logger.warning("Entering temporary stop state")
                    self.in_temp_stop_state = True
                    self.temp_stop_start_time = current_time
                    self.send_udp_message("TEMP STOP (Train stopped on GPIO 55 for %ss)" % int(current_time - self.last_gpio_55_time))
                
                # Check GPIO 31 - if it has been high continuously for more than 20 seconds
                if (self.gpio_31_state == 1 and 
                    self.last_gpio_31_time is not None and 
                    current_time - self.last_gpio_31_time > 20.0):
                    Log.logger.warning("=== GPIO 31 STUCK IN HIGH STATE ===")
                    Log.logger.warning("Sensor has been continuously high for %ss", int(current_time - self.last_gpio_31_time))
                    Log.logger.warning("Train likely stopped on sensor")
                    Log.logger.warning("Entering temporary stop state")
                    self.in_temp_stop_state = True
                    self.temp_stop_start_time = current_time
                    self.send_udp_message("TEMP STOP (Train stopped on GPIO 31 for %ss)" % int(current_time - self.last_gpio_31_time))
            
            # Check for temporary stop timeout
            if self.in_temp_stop_state and self.temp_stop_start_time:
                stop_duration = current_time - self.temp_stop_start_time
                
                # Train stopped for more than the allowed time
                if stop_duration > TEMP_STOP_TIMEOUT:
                    Log.logger.warning("=== TEMP STOP TIMEOUT EXCEEDED ===")
                    Log.logger.warning("CURRENT AXLE COUNTS: GPIO 55 = %s, GPIO 31 = %s", self.axle_count_55, self.axle_count_31)
                    Log.logger.warning("DURATION: %ss (limit: %ss)", int(stop_duration), int(TEMP_STOP_TIMEOUT))
                    Log.logger.info("=== SENDING STOP FAILURE ===")
                    self.send_udp_message("STOP FAILURE (Train stopped for %ss, exceeding %ss limit. Axle counts: GPIO 55 = %s, GPIO 31 = %s)" % 
                        (int(stop_duration), int(TEMP_STOP_TIMEOUT), self.axle_count_55, self.axle_count_31))
                    Log.logger.warning("Train stop timeout exceeded: %ss", int(stop_duration))
                    self.reset_state()
            
            # Check for false trigger (train started but didn't complete passing)
            if not self.in_temp_stop_state and self.last_axle_time:
                time_since_last_axle = current_time - self.last_axle_time
                
                # No axle detected for a long time (8 minutes) - likely a false trigger or abandoned train
                if time_since_last_axle > 480.0:  # 8 minutes
                    Log.logger.warning("=== NO AXLE DETECTION TIMEOUT ===")
                    Log.logger.warning("CURRENT AXLE COUNTS: GPIO 55 = %s, GPIO 31 = %s", self.axle_count_55, self.axle_count_31)
                    Log.logger.warning("TIME SINCE LAST AXLE: %ss", int(time_since_last_axle))
                    Log.logger.info("=== SENDING STOP FAILURE ===")
                    self.send_udp_message("STOP FAILURE (No axles detected for %ss. Incomplete counts: GPIO 55 = %s, GPIO 31 = %s)" % 
                        (int(time_since_last_axle), self.axle_count_55, self.axle_count_31))
                    Log.logger.warning("Train detection timeout: %ss without new axles", int(time_since_last_axle))
                    self.reset_state()
                    
                # Check for special case: only one sensor triggered but not the other for 30 seconds
                elif ((self.axle_count_55 > 0 and self.axle_count_31 == 0) or 
                      (self.axle_count_31 > 0 and self.axle_count_55 == 0)) and time_since_last_axle > 30.0:
                    active_sensor = "55" if self.axle_count_55 > 0 else "31"
                    Log.logger.warning("=== SINGLE SENSOR TIMEOUT ===") 
                    Log.logger.warning("ACTIVE SENSOR: GPIO %s", active_sensor)
                    Log.logger.warning("AXLE COUNTS: GPIO 55 = %s, GPIO 31 = %s", self.axle_count_55, self.axle_count_31)
                    Log.logger.warning("TIME SINCE LAST AXLE: %ss", int(time_since_last_axle))
                    Log.logger.info("=== SENDING STOP FAILURE ===")
                    self.send_udp_message("STOP FAILURE (Only GPIO %s triggered with %s axles, likely not a train)" % 
                        (active_sensor, max(self.axle_count_55, self.axle_count_31)))
                    Log.logger.warning("Single sensor timeout: Only GPIO %s triggered", active_sensor)
                    self.reset_state()

    def reset_state(self):
        """Reset all state variables after train passing or timeout."""
        Log.logger.info("=== RESETTING SYSTEM STATE ===")
        Log.logger.info("FINAL AXLE COUNTS: GPIO 55 = %s, GPIO 31 = %s", self.axle_count_55, self.axle_count_31)
        
        self.train_detected = False
        self.axle_count_55 = 0
        self.axle_count_31 = 0
        self.first_sensor_triggered = None
        self.last_axle_time = None
        self.in_temp_stop_state = False
        self.temp_stop_start_time = None
        self.start_sent = False
        self.last_gpio_55_time = None
        self.last_gpio_31_time = None
        self.gpio_55_received = False
        self.gpio_31_received = False
        self.first_trigger_sensor = None
        Log.logger.info("System state reset, ready for new train")
        Log.logger.info("=====================================")

    def send_buffer(self):
        """Send buffered data to the server every 100ms."""
        while True:
            time.sleep(SEND_INTERVAL)  # Wait 100ms before sending
            with self.lock:
                if len(self.buffer) >= BUFFER_SIZE:
                    packet = b"".join(self.buffer)  # Combine samples
                    
                    # Attempt to send data, reconnect on failure
                    try:
                        self.client_socket.sendto(packet, (SERVER_IP, SERVER_PORT))  # Send data
                        print("Sent %s bytes (%s samples)" % (len(packet), len(self.buffer)))
                        self.buffer.clear()  # Clear buffer after sending
                    except OSError as e:
                        Log.logger.error("Network error: %s", str(e))
                        self.client_socket = self.create_socket()  # Reconnect

if __name__ == '__main__':
    my_log = Log()
    Log.logger.info("Bi-directional Train Detection System started")
    Log.logger.info("System will activate when either GPIO 55 or GPIO 31 detects first axle")
    Log.logger.info("Enhanced false trigger detection enabled for both directions")
    Log.logger.info("=====================================")
    
    # Initialize GPIOs
    pmm_gpio_obj = PMM_GPIO([55, 31])
    
    # Start a separate thread for sending data every 100ms
    send_thread = threading.Thread(target=pmm_gpio_obj.send_buffer, daemon=True)
    send_thread.start()
    
    # Start a separate thread for checking timeouts
    timeout_thread = threading.Thread(target=pmm_gpio_obj.check_timeouts, daemon=True)
    timeout_thread.start()
    
    # Start a separate thread for checking false trigger conditions
    false_trigger_thread = threading.Thread(target=pmm_gpio_obj.stop_conditions_check, daemon=True)
    false_trigger_thread.start()
    
    # Main loop to read GPIOs every 1ms
    try:
        while True:
            pmm_gpio_obj.read_gpios()
            time.sleep(SAMPLE_INTERVAL)
    except KeyboardInterrupt:
        Log.logger.info("System shutdown") 
