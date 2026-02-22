import json
import sys
from os import path
from typing import NamedTuple
import json_checker
from json_checker import Checker
sys.path.insert(1, "/home/root/habd_prox_dam/src/common")
from habd_log import *

class ConfRead:
    schema = {
        "COMMENT": str,
        "VERSION": str,
        "NETWORK": {
            "SERVER_IP": str,
            "SERVER_PORT": int
        },
        "SAMPLING": {
            "BUFFER_SIZE": int,
            "SAMPLE_INTERVAL": float,
            "SEND_INTERVAL": float
        },
        "TIMEOUTS": {
            "AXLE_DETECTION_INTERVAL": float,
            "NO_NEW_AXLE_TIMEOUT": int,
            "TEMP_STOP_TIMEOUT": int,
            "STUCK_SENSOR_TIMEOUT": int,
            "LONG_INACTIVITY_TIMEOUT": int,
            "SINGLE_SENSOR_TIMEOUT": int,
            "FALSE_TRIGGER_TIMEOUT": float,
            "NO_SECOND_SENSOR_TIMEOUT": int
        },
        "GPIO": {
            "SENSORS": list
        },
        "LOGS": {
            "ENABLED": bool
        }
    }
    
    def __init__(self):
        self.comment = None
        self.version = None
        self.network = None
        self.sampling = None
        self.timeouts = None
        self.gpio = None
        self.logs = None
        self.json_data = None
        
    def read_cfg(self, file_name):
        if not path.exists(file_name):
            Log.logger.critical("{file_name} not found. Program terminated.")
            sys.exit(1)
            
        with open(file_name) as f:
            try:
                self.json_data = json.load(f)
                Log.logger.info("Configuration File: {} loaded successfully.".format(file_name))
                #Log.logger.info("Configuration File: {file_name} loaded successfully.")
            except json.JSONDecodeError as jex:
                Log.logger.critical("{file_name} does not contain valid JSON.\n{jex}\nProgram terminated.")
                sys.exit(2)
                
        # Validate schema
        try:
            checker = Checker(ConfRead.schema)
            result = checker.validate(self.json_data)
            Log.logger.info("Schema validation successful.".format(result))
            #Log.logger.info("Schema validation successful: {result}")
        except json_checker.core.exceptions.DictCheckerError as err:
            Log.logger.critical("{file_name} is not valid: {err}")
            sys.exit(3)
            
        # Assign values from JSON
        try:
            self.comment = self.json_data['COMMENT']
            self.version = self.json_data['VERSION']
            self.network = self.json_data['NETWORK']
            self.sampling = self.json_data['SAMPLING']
            self.timeouts = self.json_data['TIMEOUTS']
            self.gpio = self.json_data['GPIO']
            self.logs = self.json_data['LOGS']
            Log.logger.info("Configuration File: {} read successfully.".format(file_name))
            #Log.logger.info("Configuration File: {file_name} read successfully.")
        except KeyError as jex:
            Log.logger.critical("{file_name} is missing required data: {jex}")
            sys.exit(3)


if __name__ == "__main__":
    my_log = Log()
    cfg = ConfRead()
    cfg.read_cfg('/home/root/habd_prox_dam/config/proxi-cli.conf')
    
    # For testing: print configuration
    Log.logger.info("Network settings: {}".format(cfg.network))
    Log.logger.info("Sampling settings: {}".format(cfg.sampling))
    Log.logger.info("Timeout settings: {}".format(cfg.timeouts))
    Log.logger.info("GPIO sensors: {}".format(cfg.gpio))

