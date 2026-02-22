'''
*****************************************************************************
* File        : habd_conf_right.py
* Module      : habd_dam
* Version     : 1.0
* Date        : 28/04/2025
* Description : HABD Right Temperature (RT) Data Acquisition Configuration Reader
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ------------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*****************************************************************************
'''

''' Import required Python packages '''
import json
import sys
from os import path
from typing import NamedTuple

import json_checker
from json_checker import Checker

sys.path.insert(1, "/home/l2m/habd-v1/src/habd_common")
from habd_log import *

class ConfRead:
    schema = {
        "COMMENT": str,
        "VERSION": str,
        "DP": {
            "DPU_ID": str,
            "DPU_IP": str,
            "LOCATION": str
        },
        "LOCAL_MESSAGE_BROKER": {
            "BROKER_IP_ADDRESS": str,
            "USERNAME": str,
            "PASSWORD": str,
            "PORT": int
        },
        "REMOTE_MESSAGE_BROKER": {
            "BROKER_IP_ADDRESS": str,
            "USERNAME": str,
            "PASSWORD": str,
            "PORT": int
        },
        "NETWORK": {
            "UDP_PORT": int,
            "BB_LISTEN_PORT": int,
            "BB_IP": str
        },
        "DATA": {
            "MAX_PACKET_SIZE": int,
            "SAMPLES_PER_INTERVAL": int
        },
        "CSV": {
            "INPCSV_PATH": str,
            "OUTPUT_PLOT_PATH": str,
            "OUTCSV_PATH": str,
            "MAX_CSV_FILES": int,
            "CSV_FILE_PREFIX": str,
            "CSV_FILE_EXTENSION": str,
            "CSV_COLUMN_HEADER": str
        },
        "MQTT": {
            "TRIGGER_TOPIC": str,
            "CSV_TOPIC": str,
            "WHEEL_INFO_TOPIC": str,
            "AXLE_SPEED_TOPIC": str,
            "OUTPUT_TOPIC": str
        },
        "CONFIGURATION": {
            "DELINEATION_FACTOR": float,
            "TIME_DURATION": int
        }
    }

    def __init__(self):
        self.comment = None
        self.version = None
        self.dp = None
        self.lmb = None
        self.rmb = None
        self.network = None
        self.data = None
        self.csv = None
        self.mqtt = None
        self.configuration = None
        self.json_data = None

    def read_cfg(self, file_name):
        if not path.exists(file_name):
            Log.logger.critical(f"{file_name} not found. Program terminated.")
            sys.exit(1)

        with open(file_name) as f:
            try:
                self.json_data = json.load(f)
                Log.logger.info(f"Configuration File: {file_name} loaded successfully.")
            except json.JSONDecodeError as jex:
                Log.logger.critical(f"{file_name} does not contain valid JSON.\n{jex}\nProgram terminated.")
                sys.exit(2)

        # Validate schema
        try:
            checker = Checker(ConfRead.schema)
            result = checker.validate(self.json_data)
            Log.logger.info(f"Schema validation successful: {result}")
        except json_checker.core.exceptions.DictCheckerError as err:
            Log.logger.critical(f"{file_name} is not valid: {err}")
            sys.exit(3)

        # Assign values from JSON
        try:
            self.comment = self.json_data['COMMENT']
            self.version = self.json_data['VERSION']
            self.dp = self.json_data['DP']
            self.lmb = self.json_data['LOCAL_MESSAGE_BROKER']
            self.rmb = self.json_data['REMOTE_MESSAGE_BROKER']
            self.network = self.json_data['NETWORK']
            self.data = self.json_data['DATA']
            self.csv = self.json_data['CSV']
            self.mqtt = self.json_data['MQTT']
            self.configuration = self.json_data['CONFIGURATION']

            Log.logger.info(f"Configuration File: {file_name} read successfully.")
        except KeyError as jex:
            Log.logger.critical(f"{file_name} is missing required data: {jex}")
            sys.exit(3)

if __name__ == "__main__":
    my_log = Log('dam', 'rht')
    cfg = ConfRead()
    cfg.read_cfg('/home/l2m/habd-v1/config/habd-right.conf')

    '''
    Log.logger.info(f"DP: {cfg.dp}")
    Log.logger.info(f"Local Message Broker: {cfg.lmb}")
    Log.logger.info(f"Remote Message Broker: {cfg.rmb}")
    Log.logger.info(f"Network: {cfg.network}")
    Log.logger.info(f"Data Settings: {cfg.data}")
    Log.logger.info(f"CSV Settings: {cfg.csv}")
    Log.logger.info(f"MQTT Topics: {cfg.mqtt}")
    '''
