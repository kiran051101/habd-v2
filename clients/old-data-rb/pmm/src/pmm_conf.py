'''
*****************************************************************************
*File : pmm_conf.py
*Module : PMM 
*Purpose : PMM configuration class and functions 
*Author : Rashmi Kumari 
*Copyright : Copyright 2020, Lab to Market Innovations Private Limited
*****************************************************************************
'''

'''import python packages'''
import json
import sys
import threading
from os import path
from typing import NamedTuple

import json_checker
from json_checker import Checker
#from json_checker.core.exceptions import CheckerError
from pmm_log import Log

class ConfRead:
    schema = {
        "COMMENT": str,
        "VERSION": str,
        "POINT":
            {
                "POINT_ID": str,
                "IP_ADDRESS": str,
                "MSG_INTERVAL": int,
                "TIMEOUT_INTERVAL": int,
                "SECTION_CHECK": bool,
            },
        "LOCAL_MESSAGE_BROKER":
            {
                "BROKER_IP_ADDRESS": str,
                "USERNAME": str,
                "PASSWORD": str,
                "PORT": int
            },
        "GPIO":
            {
                "NWR": int,
                "NWKR": int,
                "RWR": int,
                "RWKR": int,
                "AMDR": int
            },
        "NTP_SERVER_IP": str

    }

    def __init__(self):
        self.comment = None
        self.version = None
        self.point = None
        self.lmb = None
        self.gpio = None
        self.json_data = None
        self.ntp_server = None

    def read_cfg(self, file_name):
            if path.exists(file_name):
                with open(file_name) as f:
                    try:
                        self.json_data = json.load(f)
                        # logging.debug("Pizza created: {} (${})".format(self.name, self.price))
                        Log.logger.info(
                            "Configuration File : {} loaded successfully\n".format(file_name, self.json_data))
                        # Log.logger.info(f'Configuration File: {file_name} loaded successfully\n {self.json_data}')
                    except json.JSONDecodeError as jex:
                        Log.logger.critical(
                            "{} does not have valid Json Config\n{}\n  Program terminated".format(file_name, jex))
                        sys.exit(2)
            else:
                Log.logger.critical("{} not found. Program terminated".format(file_name))
                sys.exit(1)

            try:
                checker = Checker(ConfRead.schema)
                Log.logger.info(checker)
                result = checker.validate(self.json_data)
                Log.logger.info("Checked OK. Result: {}".format(file_name, result))
            except jsonchecker.core.exceptions.DictCheckerError as err:
                Log.logger.critical("{} is not valid {}".format(file_name, err))
                sys.exit(3)

            try:
                    self.comment = self.json_data['COMMENT']
                    self.version = self.json_data['VERSION']

                    self.point = self.json_data['POINT']
                    self.lmb = self.json_data['LOCAL_MESSAGE_BROKER']
                    self.gpio = self.json_data['GPIO']
                    self.ntp_server = self.json_data['NTP_SERVER_IP']

                    Log.logger.info("Configuration File: {} Read successfully\n".format(file_name))
            except KeyError as jex:
                    Log.logger.critical("{} do not have the data: {}".format(file_name, jex))
                    sys.exit(3)

if __name__ == "__main__":
    my_log = Log()
    cfg = ConfRead()
    cfg.read_cfg('../config/pmm.conf')

    # Log.logger.info('******************  In Main Program *******************')
    Log.logger.info("POINT:{}".format(cfg.point))
    Log.logger.info("LOCAL MSG BROKER:{}".format(cfg.lmb))
    Log.logger.info("LOCAL MSG BROKER:{}".format(cfg.lmb["BROKER_IP_ADDRESS"]))
    Log.logger.info("GPIO:{}".format(cfg.gpio))
    Log.logger.info("NTP SERVER IP:{}".format(cfg.ntp_server))
