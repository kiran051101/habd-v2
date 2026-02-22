import mraa
import time
import sys

from pmm_log import Log

class pmm_gpio:
    def __init__(self):
        pass

    def pmm_read_gpio(self, gpio_num_param):
        gpio_obj = mraa.Gpio(gpio_num_param)
        #gpio_obj.dir(mraa.DIR_OUT)
        Log.logger.info(gpio_obj.read())

    def pmm_write_gpio(self, gpio_no_param, gpio_status_param):

        gpio_obj = mraa.Gpio(gpio_no_param)
        gpio_obj.dir(mraa.DIR_OUT)

        gpio_obj.write(gpio_status_param)
        Log.logger.info("GPIO:{} GPIO STATUS: {}".format(gpio_no_param,gpio_status_param))
        #Log.logger.info("Configuration File : {} loaded successfully\n".format(file_name, self.json_data))
        time.sleep(0.1)

if __name__ == '__main__':
    if Log.logger is None:
        Log()
    Log.logger.info("PM start")
    # create class object
    pmm_gpio_obj = pmm_gpio()

    while True:
        pmm_gpio_obj.pmm_write_gpio(49,0)
        time.sleep(2)
        pmm_gpio_obj.pmm_read_gpio(49)
        time.sleep(2)
        pmm_gpio_obj.pmm_write_gpio(49,1)
        time.sleep(2)
        pmm_gpio_obj.pmm_read_gpio(49)
        time.sleep(2)

    sys.exit(0)

