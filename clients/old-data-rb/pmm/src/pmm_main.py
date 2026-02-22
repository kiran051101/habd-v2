'''
*****************************************************************************
*File : pmm_main.py
*Module : PMM
*Purpose : PMM main class/functions
*Author : Sumankumar Panchal, Rashmi Kumari
*Copyright : Copyright 2020-2021, Lab to Market Innovations Private Limited
*****************************************************************************
'''

import json
import sys
import threading
import mraa
from json_checker import Checker
from json_checker.core.exceptions import CheckerError

from pmm_log import *
from mqtt_client import *
from pmm_conf import *

'''Global constant'''
HIGH = 1
LOW = 0

''' GMT and IST time difference '''
TIME_DIFF = 19800

class Pmm:
    def __init__(self, mqtt_client, cfg):
        self.mqtt_client = mqtt_client
        self.cfg = cfg
        self.nwr_pin = self.cfg.gpio["NWR"]
        self.rwr_pin = self.cfg.gpio["RWR"]
        self.nwkr_pin = self.cfg.gpio["NWKR"]
        self.rwkr_pin = self.cfg.gpio["RWKR"]
        self.amdr_pin = self.cfg.gpio["AMDR"]

        self.point_id = self.cfg.point["POINT_ID"]
        self.point_status = "none"
        self.point_mode = "none"
        self.timeout_interval = self.cfg.point["TIMEOUT_INTERVAL"]
        self.msg_interval = self.cfg.point["MSG_INTERVAL"]
        self.section_status = "none"
        self.point_in_transition = False
        self.fault_count = 0

    def validate_gpio_config(self):
        try:
            if self.nwr_pin not in [5, 7, 9, 11]:
                Log.logger.critical("NWR gpio pin - Not valid!!")
                sys.exit(0)
            else:
                pass

            if self.rwr_pin not in [5, 7, 9, 11]:
                Log.logger.critical("RWR gpio pin - Not valid!!")
                sys.exit(0)
            else:
                pass

            if self.nwkr_pin not in [55, 37, 31, 27]:
                Log.logger.critical("NWKR gpio pin - Not valid!!")
                sys.exit(0)
            else:
                pass

            if self.nwkr_pin not in [55, 37, 31, 27]:
                Log.logger.critical("NWKR gpio pin - Not valid!!")
                sys.exit(0)
            else:
                pass
        except Exception as ex:
            Log.logger.critical(
                'validate_gpio_config : exception : {}'.format(ex))

    def init_nwr_rwr(self):
        try:
            Log.logger.info("Init NWR and RWR LOW")
            nwr_gpio = mraa.Gpio(self.nwr_pin)
            nwr_gpio.dir(mraa.DIR_OUT)
            nwr_gpio.write(0)

            rwr_gpio = mraa.Gpio(self.rwr_pin)
            rwr_gpio.dir(mraa.DIR_OUT)
            rwr_gpio.write(0)

            time.sleep(0.1)
            nwr_state = nwr_gpio.read()
            rwr_state = rwr_gpio.read()
            Log.logger.info(
                "GPIO NWR = {} GPIO RWR = {} ".format(nwr_state, rwr_state))
        except Exception as ex:
            Log.logger.critical('init_nwr_rwr : exception : {}'.format(ex))

    def point_status_callback_fn(self):
        try:
            while True:
                if self.point_in_transition == False:
                    nwkr_state = self.read_nwkr()
                    rwkr_state = self.read_rwkr()
                    amdr_state = self.read_amdr()
                    if amdr_state == HIGH:
                        self.point_mode = "automate"
                    else:
                        self.point_mode = "manual"
                    if nwkr_state == HIGH and rwkr_state == LOW:
                        self.point_status = "normal"
                        my_ts = time.time() - TIME_DIFF
                        pm_str = {"ts": my_ts, "point_id": self.point_id,
                                  "point_status": self.point_status, "point_mode": self.point_mode}
                        json_pm_str = json.dumps(pm_str)
                        self.mqtt_client.pub("pmm/point_info", json_pm_str)
                        self.fault_count = 0
                    elif rwkr_state == HIGH and nwkr_state == LOW:
                        self.point_status = "reverse"
                        my_ts = time.time() - TIME_DIFF
                        pm_str = {"ts": my_ts, "point_id": self.point_id,
                                  "point_status": self.point_status, "point_mode": self.point_mode}
                        json_pm_str = json.dumps(pm_str)
                        self.mqtt_client.pub("pmm/point_info", json_pm_str)
                        self.fault_count = 0
                    else:
                        self.point_status = "fault"
                        '''wait for fault count 3 before publish'''
                        self.fault_count += 1
                        if self.fault_count > 3:
                            my_ts = time.time() - TIME_DIFF
                            pm_str = {"ts": my_ts, "point_id": self.point_id,
                                  "point_status": self.point_status, "point_mode": self.point_mode}
                            json_pm_str = json.dumps(pm_str)
                            self.mqtt_client.pub("pmm/point_info", json_pm_str)
                            self.fault_count = 0
                        else:
                            pass
                else:
                    pass
                time.sleep(self.msg_interval)
        except Exception as ex:
            Log.logger.critical('point_status_callback_fn : exception : {ex}')

    def publish_pmm_point_info(self):
        try:
            nwkr_state = self.read_nwkr()
            rwkr_state = self.read_rwkr()
            amdr_state = self.read_amdr()
            if amdr_state == HIGH:
                self.point_mode = "automate"
            else:
                self.point_mode = "manual"
            if nwkr_state == HIGH and rwkr_state == LOW:
                self.point_status = "normal"
                my_ts = time.time() - TIME_DIFF
                pm_str = {"ts": my_ts, "point_id": self.point_id,
                          "point_status": self.point_status, "point_mode": self.point_mode}
                json_pm_str = json.dumps(pm_str)
                self.mqtt_client.pub("pmm/point_info", json_pm_str)
            elif rwkr_state == HIGH and nwkr_state == LOW:
                self.point_status = "reverse"
                my_ts = time.time() - TIME_DIFF
                pm_str = {"ts": my_ts, "point_id": self.point_id,
                          "point_status": self.point_status, "point_mode": self.point_mode}
                json_pm_str = json.dumps(pm_str)
                self.mqtt_client.pub("pmm/point_info", json_pm_str)
            else:
                pass

        except Exception as ex:
            Log.logger.critical('point_status_callback_fn : exception : {ex}')

    def pm_sub_fn(self, in_client, user_data, message):
        try:
            json_msg = json.loads(message.payload.decode("utf-8"))
            Log.logger.info('pm_sub_fn : {}'.format(json_msg))
            
            if self.point_id == str(json_msg["point_id"]):
	            if self.read_amdr() == HIGH:
	                self.point_mode = "automate"
	            else:
	                self.point_mode = "manual"
	            if self.section_status == "none":
		            if str(json_msg["point_operate"]) == "normal":
		                Log.logger.info('Request for point operate: {}'.format(
		                    str(json_msg["point_operate"])))
		                if self.point_mode == "automate":
	                            self.start_nwr_relay()
		            elif str(json_msg["point_operate"]) == "reverse":
	                        Log.logger.info('Request for point operate: {}'.format(str(json_msg["point_operate"])))
	                        if self.point_mode == "automate":
	                            self.start_rwr_relay()
		            else:
		                pass
	            else:
                        Log.logger.warning('section_status : {}'.format(self.section_status))
            else:
                pass
        except Exception as ex:
            Log.logger.critical('pm_sub_fn : Exception : {}'.format(ex))

    def section_sub_fn(self, in_client, user_data, message):
        try:
            sec_json_msg = json.loads(message.payload.decode("utf-8"))
            self.section_status = sec_json_msg["section_status"]
            Log.logger.info('SECTION STATUS: {}'.format(sec_json_msg))
        except Exception as ex:
            Log.logger.critical('section_sub_fn : Exception : {}'.format(ex))

    def read_nwkr(self):
        try:
            nwkr_gpio = mraa.Gpio(self.nwkr_pin)
            nwkr_gpio.dir(mraa.DIR_IN)
            nwkr_gpio_state = nwkr_gpio.read()
            Log.logger.info("GPIO NWKR = {}".format(nwkr_gpio_state))
            return nwkr_gpio_state
        except Exception as ex:
            Log.logger.critical('read_nwkr : Exception :{}'.format(ex))

    def read_rwkr(self):
        try:
            rwkr_gpio = mraa.Gpio(self.rwkr_pin)
            rwkr_gpio.dir(mraa.DIR_IN)
            rwkr_gpio_state = rwkr_gpio.read()
            Log.logger.info("GPIO RWKR = {}".format(rwkr_gpio_state))
            return rwkr_gpio_state
        except Exception as ex:
            Log.logger.critical('read_rwkr : Exception :{}'.format(ex))

    def read_amdr(self):
        try:
            '''Read Auto/Manual Detect Relay'''
            amdr_gpio = mraa.Gpio(self.amdr_pin)
            amdr_gpio.dir(mraa.DIR_IN)
            amdr_gpio_state = amdr_gpio.read()
            Log.logger.info("GPIO AMDR = {}".format(amdr_gpio_state))
            return amdr_gpio_state
        except Exception as ex:
            Log.logger.critical('read_amdr : Exception :{}'.format(ex))

    def start_nwr_relay(self):
        try:
            Log.logger.info("Write NWR/GPIO_OUT_1")
            nwr_gpio = mraa.Gpio(self.nwr_pin)
            rwr_gpio = mraa.Gpio(self.rwr_pin)
            nwr_gpio.dir(mraa.DIR_OUT)
            rwr_gpio.dir(mraa.DIR_OUT)
            if self.read_nwkr() == HIGH or self.read_rwkr() == HIGH:
                nwr_gpio.write(HIGH)
                rwr_gpio.write(LOW)
                Log.logger.info('STARTED NWR')
                self.point_in_transition = True
            else:
                self.publish_point_fault()
                self.point_in_transition = False 
                return

            start_time = time.time()
            while True:
                current_time = time.time()
                if (current_time - start_time > self.timeout_interval):
                    Log.logger.info('STOPPED NWR')
                    nwr_gpio.write(LOW)
                    rwr_gpio.write(LOW)
                    #self.point_in_transition = False
                    break
                else:
                    pass

            time.sleep(3)
            
            if self.read_nwkr() != HIGH:
                #self.publish_point_fault()
                self.point_in_transition = False
            else:
                self.point_in_transition = False 
                self.publish_pmm_point_info()
            
            nwr_state = nwr_gpio.read()
            Log.logger.info("GPIO NWR = {}".format(nwr_state))
            return nwr_state
        except Exception as ex:
            Log.logger.critical('start_nwr_relay : Exception :{}'.format(ex))

    def start_rwr_relay(self):
        try:
            Log.logger.info("Write RWR/GPIO_OUT_1")
            nwr_gpio = mraa.Gpio(self.nwr_pin)
            rwr_gpio = mraa.Gpio(self.rwr_pin)
            nwr_gpio.dir(mraa.DIR_OUT)
            rwr_gpio.dir(mraa.DIR_OUT)
            if self.read_nwkr() == HIGH or self.read_rwkr() == HIGH:
                nwr_gpio.write(LOW)
                rwr_gpio.write(HIGH)
                Log.logger.info('RWR STARTED')
                self.point_in_transition = True
            else:
                self.publish_point_fault()
                self.point_in_transition = False
                return

            start_time = time.time()
            while True:
                current_time = time.time()
                if (current_time - start_time > self.timeout_interval):
                    Log.logger.info('STOPPED RWR')
                    nwr_gpio.write(LOW)
                    rwr_gpio.write(LOW)
                    #self.point_in_transition = False
                    break
                else:
                    pass

            time.sleep(3)

            if self.read_rwkr() != HIGH:
                #self.publish_point_fault()
                self.point_in_transition = False
            else:
                self.point_in_transition = False 
                self.publish_pmm_point_info()
            
            rwr_state = rwr_gpio.read()
            Log.logger.info("GPIO RWR = {}".format(rwr_state))
            return rwr_state
        except Exception as ex:
            Log.logger.critical('start_rwr_relay : Exception :{}'.format(ex))

    def read_nwr(self):
        try:
            nwr_gpio = mraa.Gpio(self.nwr_pin)
            nwr_gpio.dir(mraa.DIR_OUT)
            nwr_state = nwr_gpio.read()
            Log.logger.info("GPIO NWR = {}".format(nwr_state))
            return nwr_state
        except Exception as ex:
            Log.logger.critical('start_rwr_relay : Exception :{}'.format(ex))

    def read_rwr(self):
        try:
            rwr_gpio = mraa.Gpio(self.rwr_pin)
            rwr_gpio.dir(mraa.DIR_OUT)
            rwr_state = rwr_gpio.read()
            Log.logger.info("GPIO RWR = {}".format(rwr_state))
            return rwr_state
        except Exception as ex:
            Log.logger.critical('start_rwr_relay : Exception :{}'.format(ex))

    def publish_point_fault(self):
        try:
            self.point_status = "fault"
            my_ts = time.time() - TIME_DIFF
            pm_str = {"ts": my_ts, "point_id": self.point_id, "point_status": self.point_status,
                      "point_mode": self.point_mode}
            json_pm_str = json.dumps(pm_str)
            self.mqtt_client.pub("pmm/point_info", json_pm_str)
        except Exception as ex:
            Log.logger.critical(
                'publish_point_fault : Exception :{}'.format(ex))

    def read_all_relay_status(self):
        try:
            while True:
                amdr_state = self.read_amdr()
                nwr_state = self.read_nwr()
                rwr_state = self.read_rwr()
                nwkr_state = self.read_nwkr()
                rwkr_state = self.read_rwkr()
                Log.logger.info('AMDR:{}, NWR:{}, RWR:{}, NWKR:{}, RWKR:{}'.format(amdr_state, nwr_state, rwr_state, nwkr_state, rwkr_state))
                time.sleep(5)
        except Exception as ex:
            Log.logger.critical('read_all_relay_status: exception: {}'.format(ex))

    def reset_system_datetime_sub_fn(self, in_client, user_data, message):
        Log.logger.info(
            'In Sub Function:\nTopic: {} Message: {}\n'.format(message.topic, str(message.payload.decode("utf-8"))))
        try:
            json_msg = json.loads(message.payload.decode("utf-8"))
            Log.logger.info('test_sub_fn : {}'.format(json_msg))
            ts = json_msg["ts"]
            self.set_system_datetime(ts)
        except Exception as ex:
            Log.logger.critical('test_sub_fn : Exception : {}'.format(ex))

    def set_system_datetime(self, ts):
        try:
          set_time = time.localtime(ts)
          ist = pytz.timezone("Asia/Kolkata")
          data = datetime.fromtimestamp(ts,ist)
          t = data.time()
          d = data.date()
          date1 = d.strftime("%Y-%m-%d")
          time1 = t.strftime(" %H:%M:%S")
          dt = str(date1) + " " + str(time1)
          os.system(' date -s \'%s\'' % dt)
          Log.logger.info('set_system_time : ts: {} : dt: {}'.format(ts,dt))
        except Exception as ex:
            Log.logger.critical('set_system_time : Exception : {}'.format(ex))

if __name__ == "__main__":
    my_log = Log()

    cfg = ConfRead()
    cfg.read_cfg('../config/pmm.conf')

    Log.logger.info('******************  In Main Program *******************')
    Log.logger.info("POINT:{}".format(cfg.point))
    Log.logger.info("LOCAL MSG BROKER:{}".format(cfg.lmb))
    Log.logger.info("GPIO:{}".format(cfg.gpio))

    cfg_point_id = cfg.point["POINT_ID"]
    try:
        mqtt_client = MqttClient(cfg.lmb['BROKER_IP_ADDRESS'], cfg.lmb['PORT'], cfg_point_id, cfg.lmb['USERNAME'], cfg.lmb['PASSWORD'],
                                 cfg_point_id)
        mqtt_client.connect()
    except Exception as e:
        Log.logger.critical("mqtt exception: {}".format(e))

    pmm_obj = Pmm(mqtt_client, cfg)

    '''Validate gpio pin configuration'''
    pmm_obj.validate_gpio_config()

    pmm_obj.init_nwr_rwr()
	
    point_control_topic = "pms/point_control/" + cfg_point_id
    point_datetime_reset_topic = "pms/dt_reset/" + cfg_point_id

    mqtt_client.sub(point_control_topic, pmm_obj.pm_sub_fn)
    
    mqtt_client.sub(point_datetime_reset_topic, pmm_obj.reset_system_datetime_sub_fn)

    t1 = threading.Thread(target=pmm_obj.point_status_callback_fn, args=())
    t1.daemon = True
    t1.start()
    t1.join()

    time.sleep(0.001)

    while True:
        pass

sys.exit(0)
