import time
import random
import json
import paho.mqtt.client as mqtt
from datetime import datetime

BROKER = "localhost"
PORT = 1883

PROCESSED_INFO_TOPIC = "habd_pm/train_processed_info"
CONSOLIDATED_TOPIC = "habd_pm/train_consolidated_info"
RAKE_INFO_TOPIC = "habd_pm/rake_info"
LEFT_TEMP_TOPIC = "habd_pm/left_temp_info"
RIGHT_TEMP_TOPIC = "habd_pm/right_temp_info"
HABD_INFO_TOPIC = "habd_pm/habd_info"

DPU_ID = "DPU_01"
SAMPLING_TIME = 0.001
REF_SENSOR = "P2"

DEFAULT_AXLES = {
    "W": 4,
    "C": 4
}

TRAIN_TYPE_DISPLAY = [
    "Goods (Any Loco)",
    "Passenger (Any Loco)",
    "EMU/DMU (ICF or LHB)",
    "Vande Bharat"
]

TRAIN_TYPE_CODES = ["goods", "passenger", "EMU", "VB"]

LOCO_TYPES = {
    "goods": ["WDM2", "WDG2", "WAG5", "WAG7", "WAG9", "WAG12"],
    "passenger": ["WAP1", "WAP4", "WAP7"]
}

ALLOWED_TYPES = {
    "goods": ["L", "W", "V"],
    "passenger": ["L", "C", "V"],
    "EMU": ["C"],
    "VB": ["C"]
}

def generate_train_id():
    return datetime.now().strftime("T%Y%m%d%H%M%S")

def get_current_timestamp():
    return int(time.time())

def get_current_timestamp_ms():
    return time.time()

def select_train_type():
    print("\nSelect Train Type:")
    for idx, name in enumerate(TRAIN_TYPE_DISPLAY, 1):
        print(f"{idx}. {name}")
    choice = input("Enter choice (1-4): ").strip()
    if not (choice.isdigit() and 1 <= int(choice) <= 4):
        print("Invalid choice. Default: Goods.")
        choice = "1"
    return TRAIN_TYPE_CODES[int(choice) - 1], TRAIN_TYPE_DISPLAY[int(choice) - 1]

def select_loco(train_type_code):
    if train_type_code in LOCO_TYPES:
        locos = LOCO_TYPES[train_type_code]
        print(f"Select Locomotive for {TRAIN_TYPE_DISPLAY[TRAIN_TYPE_CODES.index(train_type_code)]}:")
        for idx, loco in enumerate(locos, 1):
            print(f"{idx}. {loco}")
        ch = input(f"Enter choice (1-{len(locos)}): ").strip()
        if ch.isdigit() and 1 <= int(ch) <= len(locos):
            return locos[int(ch) - 1]
        selected = random.choice(locos)
        print(f"Invalid choice. Randomly selected: {selected}")
        return selected
    elif train_type_code == "EMU":
        print("EMU/DMU: Only coaches (ICF/LHB), no locomotive.")
        return "EMU/DMU"
    elif train_type_code == "VB":
        print("Vande Bharat: Fixed composition, no locomotive.")
        return "VandeBharat"

def select_coach_type():
    print("Select Coach Type:")
    print("1. ICF")
    print("2. LHB")
    ch = input("Enter choice (1-2): ").strip()
    if ch == "1":
        return "ICF"
    elif ch == "2":
        return "LHB"
    else:
        print("Invalid choice, defaulting to ICF.")
        return "ICF"

def get_train_composition(train_type):
    allowed = ALLOWED_TYPES[train_type]
    while True:
        try:
            print(f"\nEnter composition for {train_type} (e.g., L2:6 W40:4 V1:2 or C12:4):")
            comp = input("Enter: ").strip().upper()
            parts = comp.split()
            rake_sequence = []
            for part in parts:
                if ":" not in part:
                    print("Format must be X2:6 or C10:4")
                    break
                section, axle_str = part.split(":")
                r_type = section[0]
                count = int(section[1:])
                axle_count = int(axle_str)
                if r_type not in allowed:
                    print(f"❌ '{r_type}' not allowed for {train_type}, allowed: {allowed}")
                    break
                if r_type in DEFAULT_AXLES:
                    axle_count = DEFAULT_AXLES[r_type]
                rake_sequence.append((r_type, count, axle_count))
            else:
                return rake_sequence
        except Exception as e:
            print(f"Error: {e}")

def generate_realistic_temperature_pair():
    left = round(random.uniform(25, 100), 2)
    right = left + random.uniform(-5, 5)
    right = round(max(25, min(100, right)), 2)
    return left, right

def generate_train_data():
    train_type_code, train_type_name = select_train_type()
    coach_type = None
    loco_type = None

    if train_type_code == "passenger":
        coach_type = select_coach_type()
        loco_type = select_loco(train_type_code)
    elif train_type_code == "goods":
        loco_type = select_loco(train_type_code)
    elif train_type_code == "EMU":
        coach_type = select_coach_type()
        loco_type = "EMU/DMU"
    elif train_type_code == "VB":
        loco_type = "VandeBharat"

    if train_type_code == "VB":
        print("\nVande Bharat Options:")
        print("1. 8 Coach (C8:4)")
        print("2. 16 Coach (C16:4)")
        ch = input("Select (1/2): ").strip()
        rake_sequence = []
        if ch == "1":
            rake_sequence.append(("C", 8, 4))
        else:
            rake_sequence.append(("C", 16, 4))
    else:
        rake_sequence = get_train_composition(train_type_code)

    train_id = generate_train_id()
    train_entry_time = get_current_timestamp()
    current_ts = get_current_timestamp_ms()

    total_axles = sum(count * axles for _, count, axles in rake_sequence)
    axle_ids = list(range(1, total_axles + 1))
    axle_speeds = [round(random.uniform(49, 52), 2) for _ in axle_ids]

    temp_lefts = []
    temp_rights = []

    for _ in range(total_axles):
        L, R = generate_realistic_temperature_pair()
        temp_lefts.append(L)
        temp_rights.append(R)

    rake_id_list_simple = []
    rake_id_list_detailed = []
    count_map = {"L": 1, "W": 1, "V": 1, "C": 1}

    for r_type, count, axle_count in rake_sequence:
        for _ in range(count):
            idx = count_map[r_type]
            prefix = ""
            if r_type == "L":
                prefix = f"L{idx}"
                rake_id_list_simple.append(prefix)
                for a in range(axle_count):
                    rake_id_list_detailed.append(f"{prefix}-{a + 1}")
            elif r_type == "W":
                prefix = f"W{idx}"
                rake_id_list_simple.append(prefix)
                for a in range(axle_count):
                    rake_id_list_detailed.append(f"{prefix}-{a + 1}")
            elif r_type == "V":
                prefix = f"BV{idx}"
                rake_id_list_simple.append(prefix)
                for a in range(axle_count):
                    rake_id_list_detailed.append(f"{prefix}-{a + 1}")
            elif r_type == "C":
                prefix = f"C{idx}"
                rake_id_list_simple.append(prefix)
                for a in range(axle_count):
                    rake_id_list_detailed.append(f"{prefix}-{a + 1}")
            count_map[r_type] += 1

    wheel_arr_ts = []
    wheel_dep_ts = []
    start_ms = int(current_ts * 1000)
    step_ms = int(120000 / total_axles) if total_axles > 0 else 1000

    for i in range(total_axles):
        arr = start_ms + i * step_ms
        dep = arr + step_ms // 2
        wheel_arr_ts.append(arr / 1000.0)
        wheel_dep_ts.append(dep / 1000.0)

    train_exit_time = wheel_dep_ts[-1] if wheel_dep_ts else train_entry_time

    if train_type_code == "goods":
        train_summary = f"Goods({loco_type})"
    elif train_type_code == "passenger":
        train_summary = f"{coach_type}({loco_type})"
    elif train_type_code == "EMU":
        train_summary = f"{coach_type}(EMU/DMU)"
    else:
        train_summary = "VandeBharat"

    processed_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,
        "ts": current_ts,
        "axle_ids": axle_ids,
        "axle_speeds": axle_speeds,
        "temp_lefts": temp_lefts,
        "temp_rights": temp_rights,
        "rake_id": rake_id_list_detailed,
        "remark": "SUCCESS"
    }

    consolidated_info = {
        "dpu_id": DPU_ID,
        "train_id": train_id,
        "train_entry_time": train_entry_time,
        "train_exit_time": train_exit_time,
        "total_axles": total_axles,
        "total_wheels": total_axles * 2,
        "direction": "DBU->YNK",
        "train_speed": round(sum(axle_speeds) / len(axle_speeds), 2) if axle_speeds else 0,
        "train_type": train_summary,   # <-- MATCHES GUI, e.g. LHB(WAP7), Goods(WAG12), etc.
        "train_processed": True,
        "remark": "SUCCESS"
    }

    rake_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,
        "train_entry_time": train_entry_time,
        "train_exit_time": train_exit_time,
        "sampling_time": SAMPLING_TIME,
        "ref_sensor": REF_SENSOR,
        "remark": "SUCCESS",
        "no_of_axles": total_axles,
        "no_of_rakes": len(rake_id_list_simple),
        "no_of_locos": sum(1 for x in rake_sequence if x[0] == "L"),
        "no_of_coach_wagon": sum(1 for x in rake_sequence if x[0] in ["W", "C"]),
        "no_of_brake_vans": sum(1 for x in rake_sequence if x[0] == "V"),
        "rake_ids": rake_id_list_simple,
        "wheel_arr_ts": wheel_arr_ts,
        "wheel_dep_ts": wheel_dep_ts,
    }

    habd_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,
        "ts": current_ts,
        "axle_ids": axle_ids,
        "temp_lefts": temp_lefts,
        "temp_rights": temp_rights,
        "remark": "TEMPERATURE_DATA",
    }

    left_temp_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,
        "axle_id": axle_ids,
        "temp_left": temp_lefts,
    }

    right_temp_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,
        "axle_id": axle_ids,
        "temp_right": temp_rights,
    }

    return (
        processed_info,
        consolidated_info,
        rake_info,
        habd_info,
        left_temp_info,
        right_temp_info,
        temp_lefts,
        temp_rights,
        rake_id_list_simple,
    )

def on_connect(client, userdata, flags, reasonCode, properties=None):
    print(f"[MQTT] Connected: {reasonCode}")

def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.connect(BROKER, PORT, 60)
    client.loop_start()

    (
        processed_info,
        consolidated_info,
        rake_info,
        habd_info,
        left_temp_info,
        right_temp_info,
        temp_lefts,
        temp_rights,
        rake_id_list_simple,
    ) = generate_train_data()

    client.publish(PROCESSED_INFO_TOPIC, json.dumps(processed_info))
    time.sleep(0.1)
    client.publish(CONSOLIDATED_TOPIC, json.dumps(consolidated_info))
    time.sleep(0.1)
    client.publish(RAKE_INFO_TOPIC, json.dumps(rake_info))
    time.sleep(0.1)
    client.publish(HABD_INFO_TOPIC, json.dumps(habd_info))
    time.sleep(0.1)
    client.publish(LEFT_TEMP_TOPIC, json.dumps(left_temp_info))
    time.sleep(0.1)
    client.publish(RIGHT_TEMP_TOPIC, json.dumps(right_temp_info))
    time.sleep(0.1)

    print("\n✅ All messages published successfully!")
    print(f"Train ID: {processed_info['train_id']}")
    print(f"Total Axles: {len(processed_info['axle_ids'])}")
    print(f"Max Temperature: {max(temp_lefts + temp_rights):.2f}°C")
    print(f"Train Type: {consolidated_info['train_type']}")  # <-- Always correct format for GUI
    print(f"Rake IDs: {' '.join(rake_id_list_simple)}")

    time.sleep(2)
    client.disconnect()

if __name__ == "__main__":
    main()

