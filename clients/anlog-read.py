import serial
import time
from collections import deque

# ================= SERIAL CONFIG =================
PORT = "/dev/ttymxc5"
BAUDRATE = 9600
ser = serial.Serial(PORT, BAUDRATE, timeout=0.2)

# ================= USER CONFIG ==================
SAMPLES_PER_READ = 3
MOVING_AVG_SIZE = 10
PRINT_INTERVAL = 0.2
ADC_MAX = 4095.0
SAT_MARGIN = 100

# =================================================
# ======== 2-POINT TEMPERATURE CALIBRATION ========
# =================================================
# NOTE:
# Calibration is PER CHANNEL and MUST be different

# ---------- CHANNEL 1 (WORKING) ----------
CH1_RAW_AT_T1 = 1408     # raw at ambient
CH1_T1        = 28.5     # °C

CH1_RAW_AT_T2 = 2778     # raw at hot
CH1_T2        = 100.0    # °C

# ---------- CHANNEL 2 (FIXED) ----------
CH2_RAW_AT_T1 = 1435     # raw at ambient
CH2_T1        = 28.5     # °C

CH2_RAW_AT_T2 = 2733     # raw at hot (MEASURED BY YOU)
CH2_T2        = 100.0    # °C

# =================================================
def compute_linear_coeff(raw1, t1, raw2, t2):
    m = (t2 - t1) / (raw2 - raw1)
    c = t1 - (m * raw1)
    return m, c

CH1_M, CH1_C = compute_linear_coeff(
    CH1_RAW_AT_T1, CH1_T1,
    CH1_RAW_AT_T2, CH1_T2
)

CH2_M, CH2_C = compute_linear_coeff(
    CH2_RAW_AT_T1, CH2_T1,
    CH2_RAW_AT_T2, CH2_T2
)

# ================= CRC =================
def crc16(data):
    crc = 0xFFFF
    for pos in data:
        crc ^= pos
        for _ in range(8):
            if crc & 1:
                crc >>= 1
                crc ^= 0xA001
            else:
                crc >>= 1
    return crc

# ================= MODBUS READ =================
def read_modbus_two_channels():
    slave_id = 1
    function_code = 4
    start_addr = 0
    num_regs = 2

    req = bytearray([
        slave_id, function_code,
        0x00, start_addr,
        0x00, num_regs
    ])
    crc = crc16(req)
    req.append(crc & 0xFF)
    req.append((crc >> 8) & 0xFF)

    ser.write(req)
    time.sleep(0.002)

    resp = ser.read(9)
    if len(resp) != 9:
        return None, None

    if resp[0] != slave_id or resp[1] != function_code or resp[2] != 4:
        return None, None

    ch1 = (resp[3] << 8) | resp[4]
    ch2 = (resp[5] << 8) | resp[6]
    return ch1, ch2

# ================= CONVERSION =================
def raw_to_temperature_ch1(raw):
    return (CH1_M * raw) + CH1_C

def raw_to_temperature_ch2(raw):
    return (CH2_M * raw) + CH2_C

# ================= BUFFERS =================
buf_ch1 = deque(maxlen=MOVING_AVG_SIZE)
buf_ch2 = deque(maxlen=MOVING_AVG_SIZE)

# ================= START =================
print("=" * 72)
print("Dual Channel Temperature Monitor - FINAL CALIBRATION")
print("=" * 72)
print("CH1: T = {:.5f} * Raw + {:.2f}".format(CH1_M, CH1_C))
print("CH2: T = {:.5f} * Raw + {:.2f}".format(CH2_M, CH2_C))
print("=" * 72)

last_print = time.time()

while True:
    ch1_samples = []
    ch2_samples = []

    for _ in range(SAMPLES_PER_READ):
        r1, r2 = read_modbus_two_channels()
        if r1 is not None:
            ch1_samples.append(r1)
            ch2_samples.append(r2)
        time.sleep(0.002)

    if not ch1_samples:
        continue

    raw1 = sum(ch1_samples) / len(ch1_samples)
    raw2 = sum(ch2_samples) / len(ch2_samples)

    t1 = raw_to_temperature_ch1(raw1)
    t2 = raw_to_temperature_ch2(raw2)

    buf_ch1.append(t1)
    buf_ch2.append(t2)

    avg1 = sum(buf_ch1) / len(buf_ch1)
    avg2 = sum(buf_ch2) / len(buf_ch2)

    sat1 = raw1 >= (ADC_MAX - SAT_MARGIN)
    sat2 = raw2 >= (ADC_MAX - SAT_MARGIN)

    now = time.time()
    if now - last_print >= PRINT_INTERVAL:
        last_print = now

        print("=" * 72)
        print("CH1 | Raw:{:4.0f} | T:{:6.2f} C | Avg:{:6.2f} C{}".format(
            raw1, t1, avg1, " [NEAR SAT!]" if sat1 else ""))
        print("CH2 | Raw:{:4.0f} | T:{:6.2f} C | Avg:{:6.2f} C{}".format(
            raw2, t2, avg2, " [NEAR SAT!]" if sat2 else ""))
        print("=" * 72)

