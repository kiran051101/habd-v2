import time
import random
import json
import paho.mqtt.client as mqtt
from datetime import datetime

# MQTT Broker settings
BROKER = "localhost"
PORT = 1883

# MQTT Topics
PROCESSED_INFO_TOPIC = "habd_pm/train_processed_info"
CONSOLIDATED_TOPIC = "habd_pm/train_consolidated_info"
RAKE_INFO_TOPIC = "habd_pm/rake_info"
LEFT_TEMP_TOPIC = "habd/left_temp_info"
RIGHT_TEMP_TOPIC = "habd/right_temp_info"
HABD_INFO_TOPIC = "habd_pm/habd_info"

# Configuration
DPU_ID = "DPU_02"
SAMPLING_TIME = 0.001
REF_SENSOR = "P2"

# Default axle rules
DEFAULT_AXLES = {
    "W": 4,  # Wagon
    "C": 4   # Coach
}

# Allowed types by train-type
ALLOWED_TYPES = {
    "LWV": ["L", "W", "V"],            # Goods
    "LC": ["L", "C", "V"],             # Passenger
    "EMU": ["C"],                      # EMU/MEMU
    "MEMU": ["C"],                     # MEMU
    "VB": ["C"]                        # Vande Bharat
}

def generate_train_id():
    return datetime.now().strftime("T%Y%m%d%H%M%S")

def get_current_timestamp():
    return int(time.time())

def get_current_timestamp_ms():
    return time.time()

def select_train_type():
    print("\nSelect Train Type:")
    print("1. LWV (Goods Train)")
    print("2. LC (Passenger Train)")
    print("3. EMU/MEMU")
    print("4. Vande Bharat")

    choice = input("Enter choice (1-4): ").strip()

    mapping = {
        "1": "LWV",
        "2": "LC",
        "3": "EMU",
        "4": "VB"
    }

    return mapping.get(choice, None)

# ✅ Parse user composition like L2:6 W40:4 V1:2
def get_train_composition(train_type):
    allowed = ALLOWED_TYPES[train_type]

    while True:
        try:
            print(f"\nEnter composition for {train_type} (Example: L2:6 W40:4 V1:2)")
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

                # ✅ Validate by train type
                if r_type not in allowed:
                    print(f"❌ ERROR: '{r_type}' is not allowed for Train Type {train_type}")
                    print(f"Allowed: {allowed}")
                    break

                # ✅ Apply default axle rules for C & W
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
    train_type = select_train_type()
    if not train_type:
        print("Invalid selection.")
        exit()

    # ✅ VB has fixed compositions
    if train_type == "VB":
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
        rake_sequence = get_train_composition(train_type)

    train_id = generate_train_id()
    train_entry_time = get_current_timestamp()
    current_ts = get_current_timestamp_ms()

    # ✅ Calculate total axles
    total_axles = sum(count * axles for _, count, axles in rake_sequence)

    axle_ids = list(range(1, total_axles + 1))
    axle_speeds = [round(random.uniform(49, 52), 2) for _ in axle_ids]

    temp_lefts = []
    temp_rights = []
    for _ in range(total_axles):
        L, R = generate_realistic_temperature_pair()
        temp_lefts.append(L)
        temp_rights.append(R)

    # ✅ Rake ID generation
    rake_id_list_simple = []
    rake_id_list_detailed = []

    count_map = {"L": 1, "W": 1, "V": 1, "C": 1}

    for r_type, count, axle_count in rake_sequence:
        for _ in range(count):
            idx = count_map[r_type]

            if r_type == "L":
                rake_id_list_simple.append(f"L{idx}")
                for a in range(axle_count):
                    rake_id_list_detailed.append(f"L{idx}-{a+1}")

            elif r_type == "W":
                rake_id_list_simple.append(f"W{idx}")
                for a in range(axle_count):
                    rake_id_list_detailed.append(f"W{idx}-{a+1}")

            elif r_type == "V":
                rake_id_list_simple.append(f"BV{idx}")
                for a in range(axle_count):
                    rake_id_list_detailed.append(f"BV{idx}-{a+1}")

            elif r_type == "C":
                rake_id_list_simple.append(f"C{idx}")
                for a in range(axle_count):
                    rake_id_list_detailed.append(f"C{idx}-{a+1}")

            count_map[r_type] += 1

    # ✅ Wheel timestamps
    wheel_arr_ts = []
    wheel_dep_ts = []

    start_ms = int(current_ts * 1000)
    step_ms = int(120000 / total_axles)

    for i in range(total_axles):
        arr = start_ms + i * step_ms
        dep = arr + step_ms // 2
        wheel_arr_ts.append(arr / 1000.0)
        wheel_dep_ts.append(dep / 1000.0)

    train_exit_time = wheel_dep_ts[-1]

    # ✅ JSON structure unchanged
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
        "train_speed": round(sum(axle_speeds) / len(axle_speeds), 2),
        "train_type": train_type,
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
        "no_of_locos": sum(1 for x in rake_sequence if x[0]=='L'),
        "no_of_coach_wagon": sum(1 for x in rake_sequence if x[0] in ['W','C']),
        "no_of_brake_vans": sum(1 for x in rake_sequence if x[0]=='V'),
        "rake_ids": rake_id_list_simple,
        "wheel_arr_ts": wheel_arr_ts,
        "wheel_dep_ts": wheel_dep_ts
    }

    habd_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,
        "ts": current_ts,
        "axle_ids": axle_ids,
        "temp_lefts": temp_lefts,
        "temp_rights": temp_rights,
        "remark": "TEMPERATURE_DATA"
    }

    left_temp_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,
        "axle_id": axle_ids,
        "temp_left": temp_lefts
    }

    right_temp_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,
        "axle_id": axle_ids,
        "temp_right": temp_rights
    }

    return processed_info, consolidated_info, rake_info, habd_info, left_temp_info, right_temp_info

def on_connect(client, userdata, flags, reasonCode, properties=None):
    print(f"[MQTT] Connected: {reasonCode}")

def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.connect(BROKER, PORT, 60)
    client.loop_start()

    processed_info, consolidated_info, rake_info, habd_info, left_temp_info, right_temp_info = generate_train_data()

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

    time.sleep(2)
    client.disconnect()

if __name__ == "__main__":
    main()

