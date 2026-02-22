import sys
import socket
import mraa
import time
import struct
import threading
from habd_log import *
from proxi_cli_conf import * 

sys.path.insert(1, "/home/root/habd_prox_dam/src/common")

class PMM_GPIO:
    def __init__(self, config):
        # Load configuration
        self.config = config
        
        # Initialize GPIOs from config
        gpio_nums = self.config.gpio["SENSORS"]
        self.gpios = {num: mraa.Gpio(num) for num in gpio_nums}
        for gpio in self.gpios.values():
            gpio.dir(mraa.DIR_IN)
            
        # Network settings from config
        self.server_ip = self.config.network["SERVER_IP"]
        self.server_port = self.config.network["SERVER_PORT"]
        
        # Sampling settings from config
        self.buffer_size = self.config.sampling["BUFFER_SIZE"]
        self.sample_interval = self.config.sampling["SAMPLE_INTERVAL"]
        self.send_interval = self.config.sampling["SEND_INTERVAL"]
        
        # Timeout settings from config
        self.axle_detection_interval = self.config.timeouts["AXLE_DETECTION_INTERVAL"]
        self.no_new_axle_timeout = self.config.timeouts["NO_NEW_AXLE_TIMEOUT"]
        self.temp_stop_timeout = self.config.timeouts["TEMP_STOP_TIMEOUT"]
        self.stuck_sensor_timeout = self.config.timeouts["STUCK_SENSOR_TIMEOUT"]
        self.long_inactivity_timeout = self.config.timeouts["LONG_INACTIVITY_TIMEOUT"]
        self.single_sensor_timeout = self.config.timeouts["SINGLE_SENSOR_TIMEOUT"]
        self.false_trigger_timeout = self.config.timeouts["FALSE_TRIGGER_TIMEOUT"]
        self.no_second_sensor_timeout = self.config.timeouts["NO_SECOND_SENSOR_TIMEOUT"]
        
        # GPIO sensor numbers
        self.gpio_sensor_1 = gpio_nums[0]  # First sensor (55)
        self.gpio_sensor_2 = gpio_nums[1]  # Second sensor (31)
        
        self.buffer = []  # Buffer to store samples
        self.lock = threading.Lock()  # Thread safety
        self.client_socket = self.create_socket()  # Initialize UDP socket
        
        # Counters for axle detection
        self.axle_count_sensor_1 = 0
        self.axle_count_sensor_2 = 0
        
        # State variables for detecting groups of 1s (axles)
        self.gpio_sensor_1_state = 0  # Current state of first sensor
        self.gpio_sensor_2_state = 0  # Current state of second sensor
        self.last_gpio_sensor_1_change = 0  # Time of last state change
        self.last_gpio_sensor_2_change = 0  # Time of last state change
        
        # Additional variables for improved false trigger detection
        self.last_gpio_sensor_1_time = None  # Time of last '1' on first sensor
        self.last_gpio_sensor_2_time = None  # Time of last '1' on second sensor
        self.gpio_sensor_1_received = False  # Flag indicating first sensor has received a '1'
        self.gpio_sensor_2_received = False  # Flag indicating second sensor has received a '1'
        self.first_trigger_sensor = None  # Which sensor triggered first
        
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
            self.client_socket.sendto(message.encode(), (self.server_ip, self.server_port))
            Log.logger.info("Sent UDP message: %s", message)
        except Exception as e:
            Log.logger.warning("Failed to send UDP message: %s", str(e))
            # Try to recreate socket on failure
            self.client_socket = self.create_socket()

    def detect_axle(self, current_gpio_sensor_1, current_gpio_sensor_2, current_time):
        """
        Detect axles by identifying rising edges (0->1).
        System now activates regardless of which sensor is triggered first.
        Also handles cases where train stops with sensors in high state.
        """
        # Track when each GPIO gets a '1' - important forstuck-on detection
        if current_gpio_sensor_1 == 1:
            # Only update last time if not already in high state
            if self.gpio_sensor_1_state == 0 or self.last_gpio_sensor_1_time is None:
                self.last_gpio_sensor_1_time = current_time
            self.gpio_sensor_1_received = True
            
        if current_gpio_sensor_2 == 1:
            # Only update last time if not already in high state
            if self.gpio_sensor_2_state == 0 or self.last_gpio_sensor_2_time is None:
                self.last_gpio_sensor_2_time = current_time
            self.gpio_sensor_2_received = True
            
        # Track the first sensor that triggered
        if not self.first_trigger_sensor:
            if current_gpio_sensor_1 == 1:
                self.first_trigger_sensor = self.gpio_sensor_1
            elif current_gpio_sensor_2 == 1:
                self.first_trigger_sensor = self.gpio_sensor_2
        
        # For first GPIO sensor
        if current_gpio_sensor_1 != self.gpio_sensor_1_state:
            self.gpio_sensor_1_state = current_gpio_sensor_1
            self.last_gpio_sensor_1_change = current_time
            
            # Rising edge (0->1) detection for first GPIO sensor
            if current_gpio_sensor_1 == 1:
                # If no train detected yet, this is the first trigger
                if not self.train_detected:
                    self.train_detected = True
                    self.first_sensor_triggered = self.gpio_sensor_1
                    Log.logger.info("Train first detected by GPIO {} - System activated".format(self.gpio_sensor_1))
                    self.send_udp_message("START")
                    self.start_sent = True
                
                # Count axles regardless of which sensor triggered first
                self.axle_count_sensor_1 += 1
                Log.logger.info("GPIO {} axle detected! Count: {}".format(self.gpio_sensor_1, self.axle_count_sensor_1))
                self.last_axle_time = current_time
                
                # If we were in a temporary stop state, resume
                if self.in_temp_stop_state:
                    self.in_temp_stop_state = False
                    self.temp_stop_start_time = None
                    self.send_udp_message("RESUME (GPIO {} axle detected after temporary stop)".format(self.gpio_sensor_1))
                    Log.logger.warning("Train resumed after temporary stop")
        
        # For second GPIO sensor
        if current_gpio_sensor_2 != self.gpio_sensor_2_state:
            self.gpio_sensor_2_state = current_gpio_sensor_2
            self.last_gpio_sensor_2_change = current_time
            
            # Rising edge (0->1) detection for second GPIO sensor
            if current_gpio_sensor_2 == 1:
                # If no train detected yet, this is the first trigger
                if not self.train_detected:
                    self.train_detected = True
                    self.first_sensor_triggered = self.gpio_sensor_2
                    Log.logger.info("Train first detected by GPIO {} - System activated".format(self.gpio_sensor_2))
                    self.send_udp_message("START")
                    self.start_sent = True
                
                # Count axles regardless of which sensor triggered first
                self.axle_count_sensor_2 += 1
                Log.logger.info("GPIO {} axle detected! Count: {}".format(self.gpio_sensor_2, self.axle_count_sensor_2))
                self.last_axle_time = current_time
                
                # If we were in a temporary stop state, resume
                if self.in_temp_stop_state:
                    self.in_temp_stop_state = False
                    self.temp_stop_start_time = None
                    self.send_udp_message("RESUME (GPIO {} axle detected after temporary stop)".format(self.gpio_sensor_2))
                    Log.logger.warning("Train resumed after temporary stop")

    def read_gpios(self):
        """Read GPIO values, store them in buffer, and process axle counts."""
        epoch_time = time.time()  # Current epoch time
        gpio_sensor_1 = self.gpios[self.gpio_sensor_1].read()
        gpio_sensor_2 = self.gpios[self.gpio_sensor_2].read()
        
        # Pack sample (8 bytes epoch time + 1 byte GPIO sensor_1 + 1 byte GPIO sensor_2)
        sample = struct.pack("dBB", epoch_time, gpio_sensor_1, gpio_sensor_2)
        
        with self.lock:
            self.buffer.append(sample)  # Store in buffer
            
        # Process axle detection with current GPIO values
        self.detect_axle(gpio_sensor_1, gpio_sensor_2, epoch_time)
        
        # Process train completion if system is active (either sensor triggered first)
        if self.train_detected and gpio_sensor_1 == 0 and gpio_sensor_2 == 0:
            # If last axle was detected more than NO_NEW_AXLE_TIMEOUT seconds ago
            if self.last_axle_time and (epoch_time - self.last_axle_time > self.no_new_axle_timeout):
                # And we're not in a temporary stop state yet
                if not self.in_temp_stop_state:
                    # Check if counts match
                    if self.axle_count_sensor_1 == self.axle_count_sensor_2 and self.axle_count_sensor_1 > 0:
                        # Successful train passing with matching axle counts
                        Log.logger.info("=== TRAIN PASSING COMPLETE ===")
                        Log.logger.warning("FINAL AXLE COUNTS: GPIO {} = {}, GPIO {} = {}".format(self.gpio_sensor_1, self.axle_count_sensor_1, self.gpio_sensor_2, self.axle_count_sensor_2))
                        Log.logger.info("=== SENDING STOP SUCCESS ===")
                        self.send_udp_message("STOP SUCCESS (Complete train passed: {} axles counted on both sensors)".format(self.axle_count_sensor_1))
                        self.reset_state()
                    else:
                        # Counts don't match - might be a temporary stop
                        Log.logger.warning("Axle count mismatch: GPIO {} = {}, GPIO {} = {}".format(self.gpio_sensor_1, self.axle_count_sensor_1, self.gpio_sensor_2, self.axle_count_sensor_2))
                        Log.logger.warning("Potential temporary stop detected, waiting for train to resume...")
                        self.in_temp_stop_state = True
                        self.temp_stop_start_time = epoch_time
                        self.send_udp_message("TEMP STOP (Axle mismatch: GPIO {} = {}, GPIO {} = {})".format(self.gpio_sensor_1, self.axle_count_sensor_1, self.gpio_sensor_2, self.axle_count_sensor_2))

    def stop_conditions_check(self):
        """Check the STOP conditions and send the STOP message if met."""
        while True:
            time.sleep(0.5)  # Check more frequently (0.5s instead of 1s)
            if not self.start_sent:
                 continue  # Skip checking if START hasn't been sent
            current_time = time.time()
            
            # Check false trigger conditions based on which sensor triggered first
            if self.first_trigger_sensor:
                second_sensor = self.gpio_sensor_2 if self.first_trigger_sensor == self.gpio_sensor_1 else self.gpio_sensor_1
                first_sensor_time = self.last_gpio_sensor_1_time if self.first_trigger_sensor == self.gpio_sensor_1 else self.last_gpio_sensor_2_time
                second_sensor_received = self.gpio_sensor_2_received if self.first_trigger_sensor == self.gpio_sensor_1 else self.gpio_sensor_1_received
                
                # Condition 1: No '1' in first sensor for more than false_trigger_timeout sec (false trigger)
                if (first_sensor_time and 
                    current_time - first_sensor_time > self.false_trigger_timeout and
                    self.gpios[self.first_trigger_sensor].read() == 0):
                    
                    # Only apply if second sensor has not been activated yet
                    if not second_sensor_received:
                        self.send_udp_message("STOP FAILURE ({}s no further activity on GPIO {} - likely false trigger)".format(self.false_trigger_timeout, self.first_trigger_sensor))
                        self.reset_state()
                        continue
                
                # Condition 2: First sensor got 1, but second sensor never got 1 within no_second_sensor_timeout sec
                if (first_sensor_time and 
                    not second_sensor_received and 
                    current_time - first_sensor_time > self.no_second_sensor_timeout and
                    self.gpios[self.first_trigger_sensor].read() == 0):
                    
                    self.send_udp_message("STOP FAILURE ({}s no GPIO {} after GPIO {} - likely not a train)".format(self.no_second_sensor_timeout, second_sensor, self.first_trigger_sensor))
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
                # Check first GPIO sensor - if it has been high continuously for more than stuck_sensor_timeout seconds
                if (self.gpio_sensor_1_state == 1 and 
                    self.last_gpio_sensor_1_time is not None and 
                    current_time - self.last_gpio_sensor_1_time > self.stuck_sensor_timeout):
                    Log.logger.warning("=== GPIO {} STUCK IN HIGH STATE ===".format(self.gpio_sensor_1))
                    duration_1=int(current_time - self.last_gpio_sensor_1_time)
                    Log.logger.warning("Sensor has been continuously high for {}s".format(duration_1))
                    Log.logger.warning("Train likely stopped on sensor")
                    Log.logger.warning("Entering temporary stop state")
                    self.in_temp_stop_state = True
                    self.temp_stop_start_time = current_time
                    self.send_udp_message("TEMP STOP (Train stopped on GPIO {} for {}s)".format(self.gpio_sensor_1, duration_1))
                
                # Check second GPIO sensor - if it has been high continuously for more than stuck_sensor_timeout seconds
                if (self.gpio_sensor_2_state == 1 and 
                    self.last_gpio_sensor_2_time is not None and 
                    current_time - self.last_gpio_sensor_2_time > self.stuck_sensor_timeout):
                    Log.logger.warning("=== GPIO {} STUCK IN HIGH STATE ===".format(self.gpio_sensor_2))
                    duration_2=int(current_time - self.last_gpio_sensor_2_time)
                    Log.logger.warning("Sensor has been continuously high for {)}s".format(duration_2))
                    Log.logger.warning("Train likely stopped on sensor")
                    Log.logger.warning("Entering temporary stop state")
                    self.in_temp_stop_state = True
                    self.temp_stop_start_time = current_time
                    self.send_udp_message("TEMP STOP (Train stopped on GPIO {} for {)}s)".format(self.gpio_sensor_2, duration_2))
            
            # Check for temporary stop timeout
            if self.in_temp_stop_state and self.temp_stop_start_time:
                stop_duration = current_time - self.temp_stop_start_time
                
                # Train stopped for more than the allowed time
                if stop_duration > self.temp_stop_timeout:
                    Log.logger.warning("=== TEMP STOP TIMEOUT EXCEEDED ===")
                    Log.logger.warning("CURRENT AXLE COUNTS: GPIO {} = {}, GPIO {} = {}".format(self.gpio_sensor_1, self.axle_count_sensor_1, self.gpio_sensor_2, self.axle_count_sensor_2))
                    duration_3=int(stop_duration)
                    limit_1=int(self.temp_stop_timeout)
                    Log.logger.warning("DURATION: {}s (limit: {}s)".format(duration_3, limit_1))
                    Log.logger.info("=== SENDING STOP FAILURE ===")
                    self.send_udp_message("STOP FAILURE (Train stopped for {}s, exceeding {}s limit. Axle counts: GPIO {} = {}, GPIO {} = {})".format(duration_3, limit_1, self.gpio_sensor_1, self.axle_count_sensor_1, self.gpio_sensor_2, self.axle_count_sensor_2))
                    Log.logger.warning("Train stop timeout exceeded: {}s".format(duration_3))
                    self.reset_state()
            
            # Check for false trigger (train started but didn't complete passing)
            if not self.in_temp_stop_state and self.last_axle_time:
                time_since_last_axle = current_time - self.last_axle_time
                
                # No axle detected for a long time - likely a false trigger or abandoned train
                if time_since_last_axle > self.long_inactivity_timeout:
                    Log.logger.warning("=== NO AXLE DETECTION TIMEOUT ===")
                    Log.logger.warning("CURRENT AXLE COUNTS: GPIO {} = {}, GPIO {} = {}".format(self.gpio_sensor_1, self.axle_count_sensor_1, self.gpio_sensor_2, self.axle_count_sensor_2))
                    duration_4=int(time_since_last_axle)
                    Log.logger.warning("TIME SINCE LAST AXLE: {}s".format(duration_4))
                    Log.logger.info("=== SENDING STOP FAILURE ===")
                    self.send_udp_message("STOP FAILURE (No axles detected for {}s. Incomplete counts: GPIO {} = {}, GPIO {} = {})".format(duration_4, self.gpio_sensor_1, self.axle_count_sensor_1, self.gpio_sensor_2, self.axle_count_sensor_2))
                    Log.logger.warning("Train detection timeout: {}s without new axles".format(duration_4))
                    self.reset_state()
                    
                # Check for special case: only one sensor triggered but not the other
                elif ((self.axle_count_sensor_1 > 0 and self.axle_count_sensor_2 == 0) or 
                      (self.axle_count_sensor_2 > 0 and self.axle_count_sensor_1 == 0)) and time_since_last_axle > self.single_sensor_timeout:
                    active_sensor = self.gpio_sensor_1 if self.axle_count_sensor_1 > 0 else self.gpio_sensor_2
                    Log.logger.warning("=== SINGLE SENSOR TIMEOUT ===") 
                    Log.logger.warning("ACTIVE SENSOR: GPIO {}".format(active_sensor))
                    Log.logger.warning("AXLE COUNTS: GPIO {} = {}, GPIO {} = {}".format(self.gpio_sensor_1, self.axle_count_sensor_1, self.gpio_sensor_2, self.axle_count_sensor_2))
                    Log.logger.warning("TIME SINCE LAST AXLE: {}s".format(duration_4))
                    Log.logger.info("=== SENDING STOP FAILURE ===")
                    trig_1=max(self.axle_count_sensor_1, self.axle_count_sensor_2) 
                    self.send_udp_message("STOP FAILURE (Only GPIO {} triggered with {} axles, likely not a train)".format(active_sensor, trig_1))
                    Log.logger.warning("Single sensor timeout: Only GPIO {} triggered".format(active_sensor))
                    self.reset_state()

    def reset_state(self):
        """Reset all state variables after train passing or timeout."""
        Log.logger.info("=== RESETTING SYSTEM STATE ===")
        Log.logger.info("FINAL AXLE COUNTS: GPIO {} = {}, GPIO {} = {}".format(self.gpio_sensor_1, self.axle_count_sensor_1, self.gpio_sensor_2, self.axle_count_sensor_2))
        
        self.train_detected = False
        self.axle_count_sensor_1 = 0
        self.axle_count_sensor_2 = 0
        self.first_sensor_triggered = None
        self.last_axle_time = None
        self.in_temp_stop_state = False
        self.temp_stop_start_time = None
        self.start_sent = False
        self.last_gpio_sensor_1_time = None
        self.last_gpio_sensor_2_time = None
        self.gpio_sensor_1_received = False
        self.gpio_sensor_2_received = False
        self.first_trigger_sensor = None
        Log.logger.info("System state reset, ready for new train")
        Log.logger.info("=====================================")

    def send_buffer(self):
        """Send buffered data to the server every send_interval ms."""
        while True:
            time.sleep(self.send_interval)  # Wait before sending
            with self.lock:
                if len(self.buffer) >= self.buffer_size:
                    packet = b"".join(self.buffer)  # Combine samples
                    
                    # Attempt to send data, reconnect on failure
                    try:
                        self.client_socket.sendto(packet, (self.server_ip, self.server_port))  # Send data
                        print("Sent {} bytes ({} samples)".format(len(packet), len(self.buffer)))
                        self.buffer.clear()  # Clear buffer after sending
                    except OSError as e:
                        Log.logger.error("Network error: {}".format(str(e)))
                        self.client_socket = self.create_socket()  # Reconnect

if __name__ == '__main__':
    my_log = Log()
    Log.logger.info("Bi-directional Train Detection System started")
    
    # Load configuration
    cfg = ConfRead()
    cfg.read_cfg('/home/root/habd_prox_dam/config/proxi-cli.conf')
    Log.logger.info("Network settings: {}".format(cfg.network))
    Log.logger.info("Sampling settings: {}".format(cfg.sampling))
    Log.logger.info("Timeout settings: {}".format(cfg.timeouts))
    Log.logger.info("GPIO sensors: {}".format(cfg.gpio))


    # Initialize with configuration
    pmm_gpio_obj = PMM_GPIO(cfg)
    
    # Start a separate thread for sending data
    Log.logger.info("Starting data sender thread (every {}s)".format(cfg.sampling['SEND_INTERVAL']))
    send_thread = threading.Thread(target=pmm_gpio_obj.send_buffer, daemon=True)
    send_thread.start()
    
    # Start a separate thread for checking timeouts
    Log.logger.info("Starting timeout monitoring thread")
    timeout_thread = threading.Thread(target=pmm_gpio_obj.check_timeouts, daemon=True)
    timeout_thread.start()
    
    # Start a separate thread for checking false trigger conditions
    Log.logger.info("Starting false trigger detection thread")
    false_trigger_thread = threading.Thread(target=pmm_gpio_obj.stop_conditions_check, daemon=True)
    false_trigger_thread.start()
    
    Log.logger.info("=====================================")
    Log.logger.info("HABD PROXIMITY DAM CLIENT")
    Log.logger.info("=====================================")
    
    # Main loop to read GPIOs at configured interval
    try:
        while True:
            pmm_gpio_obj.read_gpios()
            time.sleep(cfg.sampling["SAMPLE_INTERVAL"])
    except KeyboardInterrupt:
        Log.logger.info("System shutdown")
