import paho.mqtt.client as mqtt
from datetime import datetime, timedelta
import os
import time

MQTT_BROKER = "192.168.1.142"  # replace with actual broker IP/hostname
MQTT_PORT = 1883
MQTT_TOPIC = "ntp/sync"

def set_system_time(ist_time_str):
    try:
        # Parse the incoming IST timestamp
        dt_ist = datetime.strptime(ist_time_str, "%Y-%m-%d %H:%M:%S")

        # Convert IST to UTC (since system is in UTC)
        dt_utc = dt_ist - timedelta(hours=5, minutes=30)

        # Format for the `date` command
        formatted = dt_utc.strftime('%m%d%H%M%Y.%S')

        # Set system time (no sudo required if you're root)
        os.system("date {}".format(formatted))

        print("[Client] System time updated to: {dt_ist.strftime('%Y-%m-%d %H:%M:%S IST')}")
    except Exception as e:
        print("[Client] Error setting time: {e}")

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print("[Client] Connected to MQTT broker.")
        client.subscribe(MQTT_TOPIC)
    else:
        print("[Client] Connection failed with code {rc}")

def on_message(client, userdata, msg):
    try:
        ist_time = msg.payload.decode()
        print("[Client] Received IST time: {ist_time}")
        set_system_time(ist_time)
    except Exception as e:
        print("[Client] Error processing message: {e}")

client = mqtt.Client()
client.on_connect = on_connect
client.on_message = on_message

client.connect(MQTT_BROKER, MQTT_PORT, 60)
client.loop_start()

try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print("[Client] Stopped by user.")
    client.loop_stop()
    client.disconnect()

