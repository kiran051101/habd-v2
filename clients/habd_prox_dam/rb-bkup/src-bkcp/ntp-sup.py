import paho.mqtt.client as mqtt
from datetime import datetime, timedelta
import os
import time
import sys

MQTT_BROKER = "192.168.1.20"
MQTT_PORT = 1883
MQTT_TOPIC = "ntp/sync"

time_set = False

def set_system_time(ist_time_str):
    try:
        dt_ist = datetime.strptime(ist_time_str, "%Y-%m-%d %H:%M:%S")
        dt_utc = dt_ist - timedelta(hours=5, minutes=30)
        formatted = dt_utc.strftime('%m%d%H%M%Y.%S')
        os.system("date {}".format(formatted))
        print("[Client] System time updated to: {}".format(dt_ist.strftime('%Y-%m-%d %H:%M:%S IST')))
    except Exception as e:
        print("[Client] Error setting time: {}".format(e))

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print("[Client] Connected to MQTT broker.")
        client.subscribe(MQTT_TOPIC)
    else:
        print("[Client] Connection failed with code {}".format(rc))

def on_message(client, userdata, msg):
    global time_set
    try:
        ist_time = msg.payload.decode()
        print("[Client] Received IST time: {}".format(ist_time))
        set_system_time(ist_time)
        time_set = True
        client.disconnect()
    except Exception as e:
        print("[Client] Error processing message: {}".format(e))

client = mqtt.Client()
client.on_connect = on_connect
client.on_message = on_message

client.connect(MQTT_BROKER, MQTT_PORT, 60)
client.loop_start()

timeout = time.time() + 20

try:
    while not time_set:
        if time.time() > timeout:
            print("[Client] Timeout waiting for NTP message.")
            client.disconnect()
            break
        time.sleep(0.5)
except KeyboardInterrupt:
    print("[Client] Stopped by user.")
finally:
    client.loop_stop()
    sys.exit(0)

