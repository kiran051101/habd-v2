import mraa
import time
import sys


class pmm_gpio:
    def __init__(self):
        pass

    def pmm_read_gpio(self, gpio_num_param):
        gpio_obj = mraa.Gpio(gpio_num_param)
        #gpio_obj.dir(mraa.DIR_OUT)
        print(gpio_obj.read(),"\t")


if __name__ == '__main__':
    print("PM start")
    # create class object
    pmm_gpio_obj = pmm_gpio()

    while True:
        pmm_gpio_obj.pmm_read_gpio(31)
        time.sleep(0.01)

    sys.exit(0)

