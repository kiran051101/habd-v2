import socket
import mraa
import time
import struct
import threading

# Server details
SERVER_IP = "192.168.3.12"
SERVER_PORT = 5005

# Configuration
BUFFER_SIZE = 100   # Store 100 samples
SAMPLE_INTERVAL = 0.001  # 1ms sampling rate
SEND_INTERVAL = 0.1  # Send every 100ms

class PMM_GPIO:
    def __init__(self, gpio_nums):
        self.gpios = {num: mraa.Gpio(num) for num in gpio_nums}
        for gpio in self.gpios.values():
            gpio.dir(mraa.DIR_IN)

        self.buffer = []  # Buffer to store 100 samples
        self.lock = threading.Lock()  # Thread safety
        self.client_socket = self.create_socket()  # Initialize UDP socket
        
        # Flags and timestamps
        self.first_gpio_55 = False
        self.last_gpio_55_time = None
        self.last_gpio_31_time = None
        self.start_sent = False
        self.gpio_31_received = False

    def create_socket(self):
        """Creates and returns a new UDP socket."""
        while True:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                print("UDP socket created successfully")
                return sock
            except Exception as e:
                print("Socket creation failed:", e)
                time.sleep(1)  # Retry after 1 second

    def send_udp_message(self, message):
        """Send a simple UDP message."""
        try:
            self.client_socket.sendto(message.encode(), (SERVER_IP, SERVER_PORT))
            print("Sent UDP message:", message)
        except Exception as e:
            print("Failed to send UDP message:", e)

    def read_gpios(self):
        """Read GPIO values and store them in buffer."""
        epoch_time = time.time()  # Current epoch time
        gpio_55 = self.gpios[55].read()
        gpio_31 = self.gpios[31].read()

        # Pack sample (8 bytes epoch time + 1 byte GPIO 55 + 1 byte GPIO 31)
        sample = struct.pack("dBB", epoch_time, gpio_55, gpio_31)
        
        with self.lock:
            self.buffer.append(sample)  # Store in buffer

        # First time receiving 1 in GPIO 55
        if gpio_55 == 1:
            if not self.first_gpio_55:
                self.send_udp_message("START")
                self.first_gpio_55 = True
                self.start_sent = True

            self.last_gpio_55_time = epoch_time  # Update last 55 time

        if gpio_31 == 1:
            self.last_gpio_31_time = epoch_time  # Update last 31 time
            self.gpio_31_received = True

    def stop_conditions_check(self):
        """Check the STOP conditions and send the STOP message if met."""
        while True:
            time.sleep(1)  # Check every second
            if not self.start_sent:
                continue  # Skip checking if START hasn't been sent

            current_time = time.time()

            # Condition 1: No '1' in GPIO 55 for more than 4.6 sec
            if self.last_gpio_55_time and (current_time - self.last_gpio_55_time > 4.6):
                self.send_udp_message("STOP (4.6s no 55)")
                self.reset_flags()
                continue

            # Condition 2: GPIO 55 got 1, but GPIO 31 never got 1 within 8 sec
            if self.first_gpio_55 and not self.gpio_31_received and (current_time - self.last_gpio_55_time > 8):
                self.send_udp_message("STOP (8s no 31)")
                self.reset_flags()
                continue

            # Condition 3: No '1' in GPIO 55 for more than 5 min
            if self.last_gpio_55_time and (current_time - self.last_gpio_55_time > 300):
                self.send_udp_message("STOP (5min no 55)")
                self.reset_flags()
                continue

            # Condition 4: Both GPIO 55 & GPIO 31 got 1, then no '1' for 5 min
            if self.last_gpio_55_time and self.last_gpio_31_time:
                if (current_time - self.last_gpio_55_time > 300) and (current_time - self.last_gpio_31_time > 300):
                    self.send_udp_message("STOP (5min no 55 & 31)")
                    self.reset_flags()
                    continue

    def reset_flags(self):
        """Reset tracking flags after STOP is sent."""
        self.first_gpio_55 = False
        self.start_sent = False
        self.gpio_31_received = False
        self.last_gpio_55_time = None
        self.last_gpio_31_time = None

    def send_buffer(self):
        """Send buffered data to the server every 100ms."""
        while True:
            time.sleep(SEND_INTERVAL)  # Wait 100ms before sending
            with self.lock:
                if len(self.buffer) >= BUFFER_SIZE:
                    packet = b"".join(self.buffer)  # Combine samples
                    
                    # Attempt to send data, reconnect on failure
                    while True:
                        try:
                            self.client_socket.sendto(packet, (SERVER_IP, SERVER_PORT))  # Send data
                            print("Sent {} bytes ({} samples)".format(len(packet), BUFFER_SIZE))
                            self.buffer.clear()  # Clear buffer after sending
                            break  # Exit retry loop on success
                        except OSError as e:
                            print("Network error:", e)
                            print("Attempting to reconnect...")
                            self.client_socket = self.create_socket()  # Reconnect
                            time.sleep(1)  # Wait before retrying

if __name__ == '__main__':
    print("Proximity DAM started")

    # Initialize GPIOs
    pmm_gpio_obj = PMM_GPIO([55, 31])

    # Start a separate thread for sending data every 100ms
    send_thread = threading.Thread(target=pmm_gpio_obj.send_buffer, daemon=True)
    send_thread.start()

    # Start a separate thread for checking STOP conditions
    stop_thread = threading.Thread(target=pmm_gpio_obj.stop_conditions_check, daemon=True)
    stop_thread.start()

    # Main loop to read GPIOs every 1ms
    while True:
        pmm_gpio_obj.read_gpios()
        time.sleep(SAMPLE_INTERVAL)
