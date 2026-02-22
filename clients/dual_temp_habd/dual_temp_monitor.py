import serial
import socket
import struct
import time
import threading
import signal
import sys

# ================= CONFIGURATION =================
SERIAL_PORT = "/dev/ttymxc5"
BAUDRATE = 9600
DEST_IP = "192.168.1.99"
DEST_PORT = 5001
UDP_CONTROL_PORT = 5002

SAMPLES_PER_INTERVAL = 100  # Buffer size before sending
SAMPLE_DELAY_S = 0.001      # 1ms between samples = 1kHz sampling
ADC_MAX = 4095.0
V_RANGE = 5.0
TEMP_PER_VOLT = 85.0

# Modbus parameters
SLAVE_ID = 1
FUNCTION_CODE = 4
START_ADDR_CH1 = 0
START_ADDR_CH2 = 1

# ================= GLOBAL VARIABLES =================
running = True
reading_active = False
serial_port = None
udp_sock = None
seq_no_ch1 = 0
seq_no_ch2 = 0
serial_lock = threading.Lock()

# ================= UTILITY FUNCTIONS =================
def handle_signal(signum, frame):
    global running, reading_active
    print("\nReceived signal {}. Shutting down...".format(signum))
    running = False
    reading_active = False

def get_epoch_time_seconds():
    return time.time()

def raw_to_temperature(raw):
    voltage = (raw / ADC_MAX) * V_RANGE
    return voltage * TEMP_PER_VOLT

# ================= MODBUS CRC16 =================
def crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc >>= 1
                crc ^= 0xA001
            else:
                crc >>= 1
    return crc

# ================= MODBUS READ FUNCTION =================
def read_modbus_channel(channel):
    start_addr = START_ADDR_CH1 if channel == 1 else START_ADDR_CH2
    
    # Build request
    req = bytearray([
        SLAVE_ID,
        FUNCTION_CODE,
        0x00,
        start_addr,
        0x00,
        0x01  # Read 1 register
    ])
    
    crc_val = crc16(req)
    req.append(crc_val & 0xFF)
    req.append((crc_val >> 8) & 0xFF)
    
    with serial_lock:
        try:
            # Send request
            serial_port.write(req)
            serial_port.flush()
            
            # Wait for response
            time.sleep(0.002)  # 2ms delay
            
            # Read response (7 bytes expected)
            resp = serial_port.read(7)
            
            if len(resp) != 7:
                return None
            
            # Validate response
            if resp[0] != SLAVE_ID or resp[1] != FUNCTION_CODE or resp[2] != 2:
                return None
            
            # Extract value (big-endian)
            value = (resp[3] << 8) | resp[4]
            return value
            
        except Exception as e:
            print("Modbus read error: {}".format(e))
            return None

# ================= TEMPERATURE READING THREAD =================
def temperature_reading_loop(channel):
    global seq_no_ch1, seq_no_ch2, reading_active
    
    print("Channel {} reading thread started".format(channel))
    
    # Prepare UDP destination
    dest_addr = (DEST_IP, DEST_PORT)
    
    while reading_active:
        # Get sequence number
        if channel == 1:
            seq_no = seq_no_ch1
            seq_no_ch1 += 1
        else:
            seq_no = seq_no_ch2
            seq_no_ch2 += 1
        
        timestamp = get_epoch_time_seconds()
        
        # Collect samples
        temperature_data = []
        valid_samples = 0
        
        for i in range(SAMPLES_PER_INTERVAL):
            if not reading_active:
                break
            
            raw_value = read_modbus_channel(channel)
            
            if raw_value is not None:
                temp = raw_to_temperature(raw_value)
                temperature_data.append(temp)
                valid_samples += 1
            else:
                temperature_data.append(-999.0)  # Error indicator
            
            time.sleep(SAMPLE_DELAY_S)
        
        if valid_samples > 0:
            # Build packet - pack everything at once to avoid alignment issues
            # Format: <I (uint32) + d (double) + B (uint8) + 100f (float array)
            # The '<' ensures little-endian with no extra padding
            format_string = '<IdB{}f'.format(SAMPLES_PER_INTERVAL)
            packet = struct.pack(format_string, seq_no, timestamp, channel, *temperature_data)
            
            try:
                udp_sock.sendto(packet, dest_addr)
                avg_temp = sum(t for t in temperature_data if t != -999.0) / valid_samples
                print("CH{}: Sent packet #{} with {} samples ({:.1f} C avg)".format(
                    channel, seq_no, valid_samples, avg_temp))
            except Exception as e:
                print("Failed to send UDP packet: {}".format(e))
    
    print("Channel {} reading thread stopped".format(channel))

# ================= UDP CONTROL LISTENER =================
def udp_control_listener():
    global reading_active, seq_no_ch1, seq_no_ch2
    
    # Create control socket
    control_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    control_sock.bind(('0.0.0.0', UDP_CONTROL_PORT))
    control_sock.settimeout(1.0)  # 1 second timeout for checking running flag
    
    print("Listening for control messages on port {}".format(UDP_CONTROL_PORT))
    
    reader_threads = []
    
    while running:
        try:
            data, addr = control_sock.recvfrom(16)
            message = data.decode('utf-8').strip()
            print("Control message: {}".format(message))
            
            if message == "START":
                if not reading_active:
                    reading_active = True
                    seq_no_ch1 = 0
                    seq_no_ch2 = 0
                    
                    # Start both channel threads
                    thread_ch1 = threading.Thread(target=temperature_reading_loop, args=(1,))
                    thread_ch2 = threading.Thread(target=temperature_reading_loop, args=(2,))
                    
                    thread_ch1.start()
                    thread_ch2.start()
                    
                    reader_threads = [thread_ch1, thread_ch2]
                    
                    print("Started reading both channels")
                    
            elif message == "STOP":
                if reading_active:
                    reading_active = False
                    
                    # Wait for threads to finish
                    for thread in reader_threads:
                        thread.join()
                    
                    print("Stopped reading both channels")
                    
        except socket.timeout:
            continue
        except Exception as e:
            if running:
                print("Control listener error: {}".format(e))
    
    control_sock.close()

# ================= CLEANUP =================
def cleanup():
    global serial_port, udp_sock
    
    print("Cleaning up...")
    
    if udp_sock:
        udp_sock.close()
    
    if serial_port and serial_port.is_open:
        serial_port.close()
    
    print("Cleanup complete")

# ================= MAIN =================
def main():
    global serial_port, udp_sock, running, reading_active
    
    # Setup signal handler
    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    
    print("=" * 70)
    print("DUAL CHANNEL TEMPERATURE MONITOR - iMX6UL (Python)")
    print("=" * 70)
    
    # Initialize serial port
    try:
        serial_port = serial.Serial(
            port=SERIAL_PORT,
            baudrate=BAUDRATE,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.1,
            xonxoff=False,
            rtscts=False,
            dsrdtr=False
        )
        print("Serial port initialized: {}".format(SERIAL_PORT))
    except Exception as e:
        print("Failed to initialize serial port: {}".format(e))
        return 1
    
    # Create UDP socket for data transmission
    try:
        udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except Exception as e:
        print("Failed to create UDP socket: {}".format(e))
        cleanup()
        return 1
    
    # Start UDP control listener thread
    listener_thread = threading.Thread(target=udp_control_listener)
    listener_thread.start()
    
    print("System ready. Send START/STOP commands to port {}".format(UDP_CONTROL_PORT))
    print("Press Ctrl+C to exit")
    
    # Main loop
    try:
        while running:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nKeyboard interrupt received")
        running = False
        reading_active = False
    
    # Wait for listener thread to finish
    listener_thread.join(timeout=2)
    
    cleanup()
    return 0

if __name__ == "__main__":
    sys.exit(main())	
