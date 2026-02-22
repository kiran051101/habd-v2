import socket
import mraa
import time
import sys
import paho.mqtt.client as mqtt

# UDP & MQTT Configuration
SERVER_IP = "192.168.3.12"  # Change this to your server's IP
SERVER_PORT = 5005          # Same port as the server
MQTT_BROKER = "localhost"   # Change if MQTT broker is different
MQTT_TOPIC = "habd/trigger_flag_info"

# GPIO Setup
GPIO_T1 = 55
GPIO_T2 = 31
t1_sensor = mraa.Gpio(GPIO_T1)
t2_sensor = mraa.Gpio(GPIO_T2)
t1_sensor.dir(mraa.DIR_IN)
t2_sensor.dir(mraa.DIR_IN)

# Initialize MQTT Client
mqtt_client = mqtt.Client()
mqtt_client.connect(MQTT_BROKER, 1883, 60)

# UDP Client Socket
client_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

# Initialize Variables
axle_count = 0
t1_timestamps = []
t2_timestamps = []
seq_number = 0
mqtt_trigger_sent = False  # Ensure `true` is sent only once

class pmm_gpio:
    def __init__(self):
        pass

    def pmm_read_gpio(self):
        global axle_count, seq_number, t1_timestamps, t2_timestamps, mqtt_trigger_sent

        # Read GPIO States
        t1_state = t1_sensor.read()
        t2_state = t2_sensor.read()
        current_time = round(time.time() * 1000000, 6)  # Epoch in microseconds

        # Detect T1 (first sensor high)
        if t1_state == 1 and not t1_timestamps:
            axle_count += 1
            t1_timestamps.append((axle_count, current_time))
            print("Axle {axle_count} detected at T1: {current_time}")

            # Send MQTT `true` only once
            if not mqtt_trigger_sent:
                mqtt_client.publish(MQTT_TOPIC, "true")
                mqtt_trigger_sent = True
                print("MQTT: Published 'true'")

        # Detect T2 (second sensor high) and match with T1
        if t2_state == 1 and len(t2_timestamps) < len(t1_timestamps):
            t2_timestamps.append((axle_count, current_time))
            print("Axle {axle_count} matched at T2: {current_time}")

            # Send UDP Packet
            seq_number += 1
            # packet_data = f"{seq_number},{axle_count},{t1_timestamps[-1][1]},{t2_timestamps[-1][1]}"
            packet_data = "{},{},{},{}".format(seq_number, axle_count, t1_timestamps[-1][1], t2_timestamps[-1][1])
            client_socket.sendto(packet_data.encode(), (SERVER_IP, SERVER_PORT))

        # Check if counts match (end of train)
        if len(t1_timestamps) == len(t2_timestamps) and t1_timestamps:
            print("All axles processed. Stopping data collection.")

            # Send MQTT `false` to indicate completion
            mqtt_client.publish(MQTT_TOPIC, "false")
            print("MQTT: Published 'false'")

            # Reset timestamps & flags for next train
            t1_timestamps.clear()
            t2_timestamps.clear()
            axle_count = 0
            mqtt_trigger_sent = False  # Allow new `true` trigger

if __name__ == '__main__':
    print("Proximity DAM started")
    pmm_gpio_obj = pmm_gpio()

    try:
        while True:
            pmm_gpio_obj.pmm_read_gpio()
            time.sleep(0.01)  # 100ms sampling rate

    except KeyboardInterrupt:
        print("\nStopping script.")
        client_socket.close()
        sys.exit(0)

