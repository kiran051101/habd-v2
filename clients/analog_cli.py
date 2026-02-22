import serial
import socket
import struct
import time
import threading
import signal
import sys
from collections import deque

# ================= CONFIGURATION =================
SERIAL_PORT = "/dev/ttymxc5"
BAUDRATE = 9600
DEST_IP = "192.168.1.99"
DEST_PORT = 5001
UDP_CONTROL_PORT = 5002

SAMPLES_PER_PACKET = 100
SAMPLE_DELAY_US = 500  # 500us = 0.5ms for faster acquisition
QUEUE_MAX_SIZE = 5000

# ================= 2-POINT TEMPERATURE CALIBRATION =================
# NOTE: Calibration is PER CHANNEL and MUST be different

# ---------- CHANNEL 1 ----------
CH1_RAW_AT_T1 = 1408     # raw at ambient
CH1_T1        = 28.5     # °C
CH1_RAW_AT_T2 = 2778     # raw at hot
CH1_T2        = 100.0    # °C

# ---------- CHANNEL 2 ----------
CH2_RAW_AT_T1 = 1435     # raw at ambient
CH2_T1        = 28.5     # °C
CH2_RAW_AT_T2 = 2733     # raw at hot
CH2_T2        = 100.0    # °C

# Compute linear coefficients (m * raw + c)
def compute_linear_coeff(raw1, t1, raw2, t2):
    m = (t2 - t1) / (raw2 - raw1)
    c = t1 - (m * raw1)
    return m, c

CH1_M, CH1_C = compute_linear_coeff(CH1_RAW_AT_T1, CH1_T1, CH1_RAW_AT_T2, CH1_T2)
CH2_M, CH2_C = compute_linear_coeff(CH2_RAW_AT_T1, CH2_T1, CH2_RAW_AT_T2, CH2_T2)

# Modbus
SLAVE_ID = 1
FUNCTION_CODE = 4
START_ADDR_CH1 = 0
START_ADDR_CH2 = 1

# ================= GLOBALS =================
running = True
reading_active = False
serial_port = None
udp_sock = None
seq_no_ch1 = 0
seq_no_ch2 = 0

queue_ch1 = deque(maxlen=QUEUE_MAX_SIZE)
queue_ch2 = deque(maxlen=QUEUE_MAX_SIZE)
lock_ch1 = threading.Lock()
lock_ch2 = threading.Lock()

stats = {
    'ch1_read_count': 0,
    'ch2_read_count': 0,
    'ch1_sent_packets': 0,
    'ch2_sent_packets': 0,
    'ch1_drops': 0,
    'ch2_drops': 0,
    'read_errors': 0,
    'send_errors': 0
}

# ================= UTILITY =================
def handle_signal(signum, frame):
    global running, reading_active
    print("\nShutdown signal {}".format(signum))
    running = False
    reading_active = False

def crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc

def read_modbus_register(start_addr):
    """Optimized Modbus read"""
    req = bytearray([SLAVE_ID, FUNCTION_CODE, 0x00, start_addr, 0x00, 0x01])
    crc_val = crc16(req)
    req.extend([crc_val & 0xFF, (crc_val >> 8) & 0xFF])
    
    try:
        serial_port.write(req)
        time.sleep(0.0015)  # 1.5ms delay
        
        resp = serial_port.read(7)
        if len(resp) == 7 and resp[0] == SLAVE_ID and resp[1] == FUNCTION_CODE:
            return (resp[3] << 8) | resp[4]
        return None
    except:
        stats['read_errors'] += 1
        return None

def raw_to_temp(raw, channel):
    """Convert raw ADC value to temperature using 2-point calibration"""
    if channel == 1:
        return (CH1_M * raw) + CH1_C
    else:
        return (CH2_M * raw) + CH2_C

# ================= FAST READER =================
def fast_reader_thread():
    """Ultra-fast continuous reading"""
    global reading_active
    
    print("Fast reader started - Target: {} samples/sec per channel".format(
        int(1000000.0 / SAMPLE_DELAY_US)))
    
    sample_seq_ch1 = 0
    sample_seq_ch2 = 0
    
    while reading_active:
        # Read CH1
        ts1 = time.time()
        raw1 = read_modbus_register(START_ADDR_CH1)
        
        if raw1 is not None:
            temp1 = raw_to_temp(raw1, 1)
            with lock_ch1:
                if len(queue_ch1) < QUEUE_MAX_SIZE:
                    queue_ch1.append((sample_seq_ch1, ts1, temp1))
                    sample_seq_ch1 += 1
                    stats['ch1_read_count'] += 1
                else:
                    stats['ch1_drops'] += 1
        
        time.sleep(SAMPLE_DELAY_US / 1e6)
        
        # Read CH2
        ts2 = time.time()
        raw2 = read_modbus_register(START_ADDR_CH2)
        
        if raw2 is not None:
            temp2 = raw_to_temp(raw2, 2)
            with lock_ch2:
                if len(queue_ch2) < QUEUE_MAX_SIZE:
                    queue_ch2.append((sample_seq_ch2, ts2, temp2))
                    sample_seq_ch2 += 1
                    stats['ch2_read_count'] += 1
                else:
                    stats['ch2_drops'] += 1
        
        time.sleep(SAMPLE_DELAY_US / 1e6)
    
    print("Fast reader stopped")

# ================= PACKET SENDER =================
def packet_sender_thread(channel):
    """Build and send packets with buffering"""
    global reading_active, seq_no_ch1, seq_no_ch2
    
    queue = queue_ch1 if channel == 1 else queue_ch2
    lock = lock_ch1 if channel == 1 else lock_ch2
    
    print("Sender CH{} started".format(channel))
    dest = (DEST_IP, DEST_PORT)
    
    while reading_active:
        samples_data = []
        
        # Wait until we have enough samples
        wait_count = 0
        while len(samples_data) < SAMPLES_PER_PACKET and reading_active:
            with lock:
                # Collect available samples
                while queue and len(samples_data) < SAMPLES_PER_PACKET:
                    sample_seq, ts, temp = queue.popleft()
                    samples_data.append((ts, temp))
            
            # If not enough samples, wait a bit
            if len(samples_data) < SAMPLES_PER_PACKET:
                time.sleep(0.01)
                wait_count += 1
                
                # Send partial packet if waiting too long
                if wait_count > 20 and samples_data:
                    break
        
        if not samples_data:
            continue
        
        # Get sequence number
        if channel == 1:
            seq = seq_no_ch1
            seq_no_ch1 += 1
        else:
            seq = seq_no_ch2
            seq_no_ch2 += 1
        
        # Build packet
        try:
            packet = struct.pack('<IBB', seq, channel, len(samples_data))
            
            for ts, temp in samples_data:
                packet += struct.pack('<dd', ts, temp)
            
            udp_sock.sendto(packet, dest)
            
            if channel == 1:
                stats['ch1_sent_packets'] += 1
            else:
                stats['ch2_sent_packets'] += 1
            
            # Debug output
            if seq % 50 == 0:
                temps = [t for _, t in samples_data]
                avg = sum(temps) / len(temps)
                print("CH{}: PKT#{} | {} samples | {:.2f}C avg | Queue: {}".format(
                    channel, seq, len(samples_data), avg, len(queue)))
                
        except Exception as e:
            stats['send_errors'] += 1
            if stats['send_errors'] % 10 == 1:
                print("CH{} send error: {}".format(channel, e))
    
    print("Sender CH{} stopped".format(channel))

# ================= CONTROL LISTENER =================
def control_listener():
    global reading_active, seq_no_ch1, seq_no_ch2
    
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('0.0.0.0', UDP_CONTROL_PORT))
    sock.settimeout(1.0)
    
    print("Control listener on port {}".format(UDP_CONTROL_PORT))
    
    threads = []
    
    while running:
        try:
            data, addr = sock.recvfrom(16)
            msg = data.decode('utf-8').strip()
            print("\n>>> Control: {}".format(msg))
            
            if msg == "START" and not reading_active:
                reading_active = True
                seq_no_ch1 = 0
                seq_no_ch2 = 0
                
                with lock_ch1:
                    queue_ch1.clear()
                with lock_ch2:
                    queue_ch2.clear()
                
                for key in stats:
                    stats[key] = 0
                
                reader = threading.Thread(target=fast_reader_thread)
                reader.daemon = True
                sender1 = threading.Thread(target=packet_sender_thread, args=(1,))
                sender1.daemon = True
                sender2 = threading.Thread(target=packet_sender_thread, args=(2,))
                sender2.daemon = True
                
                reader.start()
                sender1.start()
                sender2.start()
                threads = [reader, sender1, sender2]
                
                print("Started acquisition - Target rate: ~{} samples/sec per channel".format(
                    int(1000000.0 / (SAMPLE_DELAY_US * 2))))
                
            elif msg == "STOP" and reading_active:
                reading_active = False
                for t in threads:
                    t.join(timeout=2)
                
                print("\n=== Final Stats ===")
                print("CH1: {} reads, {} pkts ({} samples), {} drops".format(
                    stats['ch1_read_count'], stats['ch1_sent_packets'],
                    stats['ch1_sent_packets'] * SAMPLES_PER_PACKET, stats['ch1_drops']))
                print("CH2: {} reads, {} pkts ({} samples), {} drops".format(
                    stats['ch2_read_count'], stats['ch2_sent_packets'],
                    stats['ch2_sent_packets'] * SAMPLES_PER_PACKET, stats['ch2_drops']))
                print("Errors: {} read, {} send".format(
                    stats['read_errors'], stats['send_errors']))
                
            elif msg == "STATS":
                print("\n=== Current Stats ===")
                print("CH1: {} reads, {} pkts".format(
                    stats['ch1_read_count'], stats['ch1_sent_packets']))
                print("CH2: {} reads, {} pkts".format(
                    stats['ch2_read_count'], stats['ch2_sent_packets']))
                print("Queue: CH1={}, CH2={}".format(len(queue_ch1), len(queue_ch2)))
                print("Errors: {} read, {} send".format(
                    stats['read_errors'], stats['send_errors']))
                
        except socket.timeout:
            continue
        except Exception as e:
            if running:
                print("Control error: {}".format(e))
    
    sock.close()

# ================= MAIN =================
def main():
    global serial_port, udp_sock, running
    
    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    
    print("=" * 70)
    print("ULTRA-FAST DUAL CHANNEL TEMPERATURE CLIENT")
    print("=" * 70)
    print("CH1 Calibration: T = {:.5f} * Raw + {:.2f}".format(CH1_M, CH1_C))
    print("CH2 Calibration: T = {:.5f} * Raw + {:.2f}".format(CH2_M, CH2_C))
    print("Sample delay: {}us (~{} Hz per channel)".format(
        SAMPLE_DELAY_US, int(1000000.0 / (SAMPLE_DELAY_US * 2))))
    print("Packet size: ~1606 bytes (100 samples with timestamps)")
    print("=" * 70)
    
    try:
        serial_port = serial.Serial(
            port=SERIAL_PORT,
            baudrate=BAUDRATE,
            timeout=0.05
        )
        print("Serial: {} @ {}".format(SERIAL_PORT, BAUDRATE))
    except Exception as e:
        print("Serial init failed: {}".format(e))
        return 1
    
    try:
        udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4*1024*1024)
        print("UDP destination: {}:{}".format(DEST_IP, DEST_PORT))
    except Exception as e:
        print("UDP init failed: {}".format(e))
        serial_port.close()
        return 1
    
    listener = threading.Thread(target=control_listener)
    listener.daemon = True
    listener.start()
    
    print("\nReady. Send START/STOP/STATS to port {}".format(UDP_CONTROL_PORT))
    
    try:
        while running:
            time.sleep(1)
    except KeyboardInterrupt:
        running = False
        reading_active = False
    
    listener.join(timeout=2)
    
    if serial_port:
        serial_port.close()
    if udp_sock:
        udp_sock.close()
    
    print("Cleanup complete")
    return 0

if __name__ == "__main__":
    sys.exit(main())
