import time
import random
import json
import paho.mqtt.client as mqtt
from datetime import datetime

# MQTT Broker settings
BROKER = "localhost"  # Change if needed
PORT = 1883

# MQTT Topics - all under habd_pm/
PROCESSED_INFO_TOPIC = "habd_pm/train_processed_info"
CONSOLIDATED_TOPIC = "habd_pm/train_consolidated_info"
RAKE_INFO_TOPIC = "habd_pm/rake_info"
LEFT_TEMP_TOPIC = "habd/left_temp_info"
RIGHT_TEMP_TOPIC = "habd/right_temp_info"
HABD_INFO_TOPIC = "habd_pm/habd_info"  # Add this topic for temperature updates

# Configuration
DPU_ID = "DPU_01"  # Change this to test different DPUs (DPU_01, DPU_02, etc.)
SAMPLING_TIME = 0.001
REF_SENSOR = "P2"

LOCO_TYPES = ["WAP7", "WAP5", "WDP4D", "WDP4", "WAG5", "WAG7", "WAG9"]
COACH_TYPES = ["ICF", "LHB"]

def generate_train_id():
    current_time = datetime.now()
    return current_time.strftime("T%Y%m%d%H%M%S")

def get_current_timestamp():
    return int(time.time())

def get_current_timestamp_ms():
    return time.time()

def get_train_composition():
    while True:
        try:
            print("Enter train composition (e.g., 'L2 W50 V1'): ")
            composition_str = input().strip().upper()
            
            if not composition_str:
                print("Please enter a valid composition!")
                continue
            
            parts = composition_str.split()
            rake_sequence = []
            total_lead_locos = 0
            total_mid_locos = 0
            total_coaches = 0
            total_brakevans = 0
            
            for part in parts:
                if part.startswith('L'):
                    count = int(part[1:])
                    rake_sequence.append(('L', count))
                    if total_lead_locos == 0:
                        total_lead_locos += count
                    else:
                        total_mid_locos += count
                elif part.startswith('W'):
                    count = int(part[1:])
                    rake_sequence.append(('W', count))
                    total_coaches += count
                elif part.startswith('V'):
                    count = int(part[1:])
                    rake_sequence.append(('V', count))
                    total_brakevans += count
            
            if total_lead_locos == 0 and total_mid_locos == 0 and total_coaches == 0 and total_brakevans == 0:
                print("At least one locomotive, wagon, or brake van must be present!")
                continue

            total_axles = (total_lead_locos * 6) + (total_mid_locos * 6) + (total_coaches * 4) + (total_brakevans * 4)

            print(f"\nParsed composition: {composition_str}")
            print(f"Lead Locos: {total_lead_locos}, Mid Locos: {total_mid_locos}, Wagons: {total_coaches}, Brake Vans: {total_brakevans}")
            print(f"Total axles: {total_axles}\n")

            return total_axles, total_lead_locos, total_mid_locos, total_coaches, total_brakevans, rake_sequence

        except ValueError:
            print("Please enter valid format (e.g., 'L2 W50 V1')!")
        except Exception as e:
            print(f"Error parsing input: {e}")

def generate_realistic_temperature_pair():
    """
    Generate realistic left and right temperature pairs
    """
    temp_left = round(random.uniform(25, 100), 2)
    
    if random.random() < 0.1:
        temp_right = temp_left + random.uniform(-15, 15)
    else:
        temp_right = temp_left + random.uniform(-5, 5)
    
    temp_right = max(25, min(100, temp_right))
    temp_right = round(temp_right, 2)
    
    return temp_left, temp_right

def generate_train_data():
    train_id = generate_train_id()
    train_entry_time = get_current_timestamp()
    current_ts = get_current_timestamp_ms()

    total_axles, lead_locos, mid_locos, num_wagons, num_brakevans, rake_sequence = get_train_composition()

    loco_type = random.choice(LOCO_TYPES)
    train_type = f"Goods Train ({loco_type})"

    axle_ids = list(range(1, total_axles + 1))
    axle_speeds = [round(random.uniform(49, 52), 2) for _ in axle_ids]
    avg_speed = round(sum(axle_speeds) / len(axle_speeds), 2)

    # Generate temperature data
    temp_lefts = []
    temp_rights = []
    
    for _ in range(total_axles):
        left_temp, right_temp = generate_realistic_temperature_pair()
        temp_lefts.append(left_temp)
        temp_rights.append(right_temp)

    # Generate rake IDs
    rake_id_list_simple = []  # For rake_info
    rake_id_list_detailed = []  # For processed_info

    axles_per_loco = 6
    axles_per_wagon = 4
    axles_per_brakevan = 4

    loco_counter = 1
    wagon_counter = 1
    brakevan_counter = 1

    for rake_type, count in rake_sequence:
        if rake_type == 'L':
            for i in range(count):
                rake_id_list_simple.append(f"L{loco_counter}")
                for axle_num in range(1, axles_per_loco + 1):
                    rake_id_list_detailed.append(f"L{loco_counter}-{axle_num}")
                loco_counter += 1
        elif rake_type == 'W':
            for i in range(count):
                rake_id_list_simple.append(f"W{wagon_counter}")
                for axle_num in range(1, axles_per_wagon + 1):
                    rake_id_list_detailed.append(f"W{wagon_counter}-{axle_num}")
                wagon_counter += 1
        elif rake_type == 'V':
            for i in range(count):
                rake_id_list_simple.append(f"BV{brakevan_counter}")
                for axle_num in range(1, axles_per_brakevan + 1):
                    rake_id_list_detailed.append(f"BV{brakevan_counter}-{axle_num}")
                brakevan_counter += 1

    # Calculate wheel timestamps
    wheel_arr_ts = []
    wheel_dep_ts = []
    start_ms = int(current_ts * 1000)
    step_ms = int(120000 / total_axles)
    
    for i in range(total_axles):
        arr_ts = start_ms + i * step_ms
        dep_ts = arr_ts + step_ms // 2
        wheel_arr_ts.append(arr_ts / 1000.0)
        wheel_dep_ts.append(dep_ts / 1000.0)

    train_exit_time = wheel_dep_ts[-1] if wheel_dep_ts else current_ts + 120

    # Prepare MQTT messages - ALL MESSAGES MUST INCLUDE DPU_ID
    processed_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,  # Include DPU_ID
        "ts": current_ts,
        "axle_ids": axle_ids,
        "axle_speeds": axle_speeds,
        "temp_lefts": temp_lefts,  # Include temperatures in processed info too
        "temp_rights": temp_rights,
        "rake_id": rake_id_list_detailed,
        "remark": "SUCCESS"
    }

    consolidated_info = {
        "dpu_id": DPU_ID,  # Include DPU_ID
        "train_id": train_id,
        "train_entry_time": train_entry_time,
        "train_exit_time": train_exit_time,
        "total_axles": total_axles,
        "total_wheels": total_axles * 2,
        "direction": "DBU->YNK",
        "train_speed": avg_speed,
        "train_type": train_type,
        "train_processed": True,
        "remark": "SUCCESS"
    }

    rake_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,  # Include DPU_ID
        "train_entry_time": train_entry_time,
        "train_exit_time": train_exit_time,
        "sampling_time": SAMPLING_TIME,
        "ref_sensor": REF_SENSOR,
        "remark": "SUCCESS",
        "no_of_axles": total_axles,
        "no_of_rakes": lead_locos + mid_locos + num_wagons + num_brakevans,
        "no_of_locos": lead_locos + mid_locos,
        "no_of_coach_wagon": num_wagons,
        "no_of_brake_vans": num_brakevans,
        "rake_ids": rake_id_list_simple,
        "wheel_arr_ts": wheel_arr_ts,
        "wheel_dep_ts": wheel_dep_ts
    }

    # Create HABD info message for temperature updates (this is what the DLM expects)
    habd_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,  # CRITICAL: Include DPU_ID
        "ts": current_ts,
        "axle_ids": axle_ids,
        "temp_lefts": temp_lefts,
        "temp_rights": temp_rights,
        "remark": "TEMPERATURE_DATA"
    }

    left_temp_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,  # Include DPU_ID
        "axle_id": axle_ids,
        "temp_left": temp_lefts
    }

    right_temp_info = {
        "train_id": train_id,
        "dpu_id": DPU_ID,  # Include DPU_ID
        "axle_id": axle_ids,
        "temp_right": temp_rights
    }

    # Print train composition for verification
    print(f"\nTrain Composition:")
    print(f"Lead Locomotives: {lead_locos}")
    print(f"Intermediate Locomotives: {mid_locos}")
    print(f"Wagons: {num_wagons}")
    print(f"Brake Vans: {num_brakevans}")
    print(f"Total Rakes: {len(rake_id_list_simple)}")
    print(f"Rake Order: {' -> '.join(rake_id_list_simple)}")
    print(f"Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"DPU ID: {DPU_ID}")  # Show which DPU we're using

    return processed_info, consolidated_info, rake_info, habd_info, left_temp_info, right_temp_info

def on_connect(client, userdata, flags, reasonCode, properties=None):
    print(f"[MQTT] Connected to broker with reason code {reasonCode}")

def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.connect(BROKER, PORT, 60)
    client.loop_start()

    # Generate all messages including habd_info
    processed_info, consolidated_info, rake_info, habd_info, left_temp_info, right_temp_info = generate_train_data()
    
    # Publish all messages with slight delays to ensure proper processing
    client.publish(PROCESSED_INFO_TOPIC, json.dumps(processed_info))
    time.sleep(0.1)
    
    client.publish(CONSOLIDATED_TOPIC, json.dumps(consolidated_info))
    time.sleep(0.1)
    
    client.publish(RAKE_INFO_TOPIC, json.dumps(rake_info))
    time.sleep(0.1)
    
    # Publish HABD info for temperature updates (this is critical)
    client.publish(HABD_INFO_TOPIC, json.dumps(habd_info))
    time.sleep(0.1)
    
    client.publish(LEFT_TEMP_TOPIC, json.dumps(left_temp_info))
    time.sleep(0.1)
    
    client.publish(RIGHT_TEMP_TOPIC, json.dumps(right_temp_info))

    print(f"\n[MQTT] Published train {processed_info['train_id']} to all topics:")
    print(f"  - {PROCESSED_INFO_TOPIC}")
    print(f"  - {CONSOLIDATED_TOPIC}")
    print(f"  - {RAKE_INFO_TOPIC}")
    print(f"  - {HABD_INFO_TOPIC}")  # This is important for temperature updates
    print(f"  - {LEFT_TEMP_TOPIC}")
    print(f"  - {RIGHT_TEMP_TOPIC}")
    print(f"Processed info contains {len(processed_info['axle_ids'])} axles")
    
    # Display temperature statistics
    print(f"\nTemperature Statistics:")
    print(f"Total axles: {len(left_temp_info['axle_id'])}")
    print(f"Max left temp: {max(left_temp_info['temp_left'])}")
    print(f"Max right temp: {max(right_temp_info['temp_right'])}")
    print(f"DPU ID used: {DPU_ID}")
    
    time.sleep(2)
    client.disconnect()

if __name__ == "__main__":
    main()
