import time

def read_sensor():
    path = "/sys/bus/iio/devices/iio:device0/in_voltage0_raw"
    scale_path = "/sys/bus/iio/devices/iio:device0/in_voltage_scale"

    while True:
        try:
            with open(path, "r") as f:
                raw_value = int(f.read().strip())

            with open(scale_path, "r") as f:
                scale = float(f.read().strip())

            voltage = raw_value * scale
            print("Raw: {}, Voltage: {:.3f}V".format(raw_value, voltage))

        except Exception as e:
            print("Error:", e)

        time.sleep(0.5)  # Read every 0.5s

read_sensor()

