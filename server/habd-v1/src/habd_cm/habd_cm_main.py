'''
*****************************************************************************
* File        : habd_cm_main.py
* Module      : habd_cm
* Version     : 1.0
* Date        : 28/04/2025
* Description : HABD Communication Module Main Class
* Author      : Akash B
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ------------------------------------------------
*   1.0       28/04/2025  Akash B    Initial version
*****************************************************************************
'''

# '''Import python packages'''
from urllib.error import HTTPError, URLError
import queue
import json
import urllib.request
import urllib.parse
from datetime import datetime
import subprocess
import sys
import signal
import time
import os
import csv

# '''Import HABD packages'''
from habd_log import *
from mqtt_client import MqttClient
from habd_cm_conf import HabdCmConfRead
from habd_event_error_pub import EventErrorPub
from datetime import datetime


class DpuCm:
    def __init__(self, cfg_obj, mq_client, cl_client, eve_err_pub_obj):
        Log.logger.info("DpuCM initialised")
        self.cfg = cfg_obj
        self.dpu_id = cfg_obj.dpu.DPU_ID
        self.site_id = cfg_obj.dpu.SITE_ID
        self.cloud_topic_prefix = self.site_id + "/" + self.dpu_id
        self.event_msg_id = 0
        self.error_msg_id = 0
        self.ee_pub = eve_err_pub_obj
        self.mqtt_client = mq_client
        self.cloud_mqtt_client = cl_client
        self.alert_msg = ''
        self.no_of_bad_wheels = 0
        self.location = cfg_obj.dpu.DPU_LOCATION
        self.trig_flag = False
        self.conn_ok = False
        # Add storage for left and right data
        self.left_data = {}
        self.right_data = {}
        # Create output directory for CSV files if it doesn't exist
        self.csv_output_dir = "/home/l2m/habd-v1/outcsv_folder/temp_out"
        os.makedirs(self.csv_output_dir, exist_ok=True)

    def sub_topic(self):
        """ Subscribe all required MQTT topics of Local MQTT broker"""
        try:
            # Train info topics
            self.mqtt_client.sub("habd_pm/train_consolidated_info", self.cloud_pub_topic)
            self.mqtt_client.sub("habd_pm/train_processed_info", self.cloud_pub_topic)
            self.mqtt_client.sub("habd_pm/rake_info", self.cloud_pub_topic)

            # HABD merged info topic
            self.mqtt_client.sub("habd/habd_info", self.cloud_pub_topic)

            # Left and right info topics (to be merged locally)
            self.mqtt_client.sub("habd/left_temp_info", self.merge_habd_info)
            self.mqtt_client.sub("habd/right_temp_info", self.merge_habd_info)

            # Existing system topics
            self.mqtt_client.sub("dpu_pm/habd_info", self.cloud_pub_topic)
            self.mqtt_client.sub("dpu_dam/health_info", self.cloud_pub_topic)
            self.mqtt_client.sub("dpu_pm/events", self.cloud_pub_topic)
            self.mqtt_client.sub("dpu_pm/errors", self.cloud_pub_topic)
            self.mqtt_client.sub("dpu_dam/events", self.cloud_pub_topic)
            self.mqtt_client.sub("dpu_dam/errors", self.cloud_pub_topic)
            self.mqtt_client.sub("dpu_dlm/events", self.cloud_pub_topic)
            self.mqtt_client.sub("dpu_dlm/errors", self.cloud_pub_topic)
            self.mqtt_client.sub("dpu_cm/events", self.cloud_pub_topic)
            self.mqtt_client.sub("dpu_cm/errors", self.cloud_pub_topic)

        except Exception as e:
            Log.logger.error(f'habd_cm: sub_topic: exception: {e}', exc_info=True)

    def cloud_pub_topic(self, in_client, user_data, message):
        """Forward MQTT messages to cloud broker with special handling for selected topics"""
        try:
            topic = message.topic

            # Map of topics that should be forwarded as-is
            fixed_topic_map = {
                "habd_pm/train_consolidated_info": "habd_pm/train_consolidated_info",
                "habd_pm/train_processed_info": "habd_pm/train_processed_info",
                "habd_pm/rake_info": "habd_pm/rake_info",
                "habd/habd_info": "habd/habd_info",
            }

            if topic in fixed_topic_map:
                cloud_topic = fixed_topic_map[topic]
                self.cloud_mqtt_client.pub(cloud_topic, message.payload)
                Log.logger.warning(
                    f'{cloud_topic} published to cloud broker!!\nPayload : {message.payload}'
                )
            else:
                # Default behaviour: add site_id/dpu_id prefix
                topic_split = topic.split("/")
                if len(topic_split) > 1:
                    cloud_topic = (self.cloud_topic_prefix + "/" + topic_split[1]).lower()
                else:
                    cloud_topic = self.cloud_topic_prefix.lower()

                self.cloud_mqtt_client.pub(cloud_topic, message.payload)
                Log.logger.info(f'{cloud_topic} forwarded to cloud broker (default mapping).')

        except Exception as e:
            Log.logger.error(f'habd_cm: cloud_pub_topic: exception: {e}', exc_info=True)

    def merge_habd_info(self, in_client, user_data, message):
        """Merge all left/right HABD info and publish a single JSON with all axle_ids"""
        try:
            topic = message.topic
            payload_str = message.payload.decode()
            data = json.loads(payload_str)

            train_id = data['train_id']

            # Use correct key names based on the actual JSON structure
            axle_key = 'axle_ids' if 'axle_ids' in data else 'axle_id'
            left_temp_key = 'temp_lefts' if 'temp_lefts' in data else 'temp_left'
            right_temp_key = 'temp_rights' if 'temp_rights' in data else 'temp_right'

            # Ensure we have the data in list format
            axle_ids = data.get(axle_key, [])
            if not isinstance(axle_ids, list):
                axle_ids = [axle_ids]

            left_temps = data.get(left_temp_key, [])
            if not isinstance(left_temps, list):
                left_temps = [left_temps]

            right_temps = data.get(right_temp_key, [])
            if not isinstance(right_temps, list):
                right_temps = [right_temps]

            # Store left or right data in memory
            for idx, axle_id in enumerate(axle_ids):
                key = f"{train_id}_{axle_id}"
                if topic == "habd/left_temp_info":
                    if key not in self.left_data:
                        self.left_data[key] = {}
                    self.left_data[key]["temp_left"] = left_temps[idx] if idx < len(left_temps) else None
                    self.left_data[key]["train_id"] = train_id
                    self.left_data[key]["axle_id"] = axle_id
                elif topic == "habd/right_temp_info":
                    if key not in self.right_data:
                        self.right_data[key] = {}
                    self.right_data[key]["temp_right"] = right_temps[idx] if idx < len(right_temps) else None
                    self.right_data[key]["train_id"] = train_id
                    self.right_data[key]["axle_id"] = axle_id

            # Find common keys
            common_keys = set(self.left_data.keys()) & set(self.right_data.keys())

            if not common_keys:
                return  # Nothing to merge yet

            # Sort by axle_id for consistent ordering
            common_keys = sorted(common_keys, key=lambda x: int(x.split("_")[1]))

            merged_axle_ids = []
            merged_temp_lefts = []
            merged_temp_rights = []

            for key in common_keys:
                merged_axle_ids.append(self.left_data[key]["axle_id"])
                merged_temp_lefts.append(self.left_data[key]["temp_left"])
                merged_temp_rights.append(self.right_data[key]["temp_right"])

                # Clean up used data
                del self.left_data[key]
                del self.right_data[key]

            # Publish merged message
            merged_data = {
                "train_id": train_id,
                "axle_ids": merged_axle_ids,
                "temp_lefts": merged_temp_lefts,
                "temp_rights": merged_temp_rights
            }

            self.mqtt_client.pub("habd/habd_info", json.dumps(merged_data))
            Log.logger.warning(f'Published full merged HABD info: {merged_data}')
            
            # Create CSV file with the merged data
            csv_filename = f"H{train_id.replace('T', '')}.csv"
            csv_path = os.path.join(self.csv_output_dir, csv_filename)
            
            try:
                with open(csv_path, 'w', newline='') as csvfile:
                    fieldnames = ['train_id', 'axle_ids', 'temp_left', 'temp_right']
                    writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                    writer.writeheader()
                    for i in range(len(merged_axle_ids)):
                        writer.writerow({
                            'train_id': train_id,
                            'axle_ids': merged_axle_ids[i],
                            'temp_left': merged_temp_lefts[i],
                            'temp_right': merged_temp_rights[i]
                        })
                Log.logger.warning(f'Created CSV file with merged HABD data: {csv_path}')
            except Exception as csv_ex:
                Log.logger.error(f'Failed to create CSV file: {csv_ex}', exc_info=True)

        except Exception as e:
            Log.logger.error(f'habd_cm: merge_habd_info: exception: {e}', exc_info=True)
    @staticmethod
    def signal_handler(signal, frame):
        Log.logger.info(f'Program Terminated by kill or ctrl-c signal: {signal}')
        sys.exit(0)




if __name__ == "__main__":
    if Log.logger is None:
        Log('cm')
    Log.logger.info("======================================================================")
    Log.logger.info(f"START OF HABD COMMUNICATION MODULE : {datetime.now()}")
    Log.logger.info("======================================================================")

    # Read configuration
    cfg = HabdCmConfRead()
    cfg.read_cfg('/home/l2m/habd-v1/config/habd_cm.conf')

    m_client = MqttClient(cfg.lmb.BROKER_IP_ADDRESS, cfg.lmb.PORT, "cm-local",
                          cfg.lmb.USERNAME, cfg.lmb.PASSWORD, 'dpu-cm')
    m_client.connect()

    c_client = MqttClient(cfg.cmb.BROKER_IP_ADDRESS, cfg.cmb.PORT, cfg.cmb.CLIENT_ID,
                          cfg.cmb.USERNAME, cfg.cmb.PASSWORD, cfg.cmb.CLIENT_ID)
    c_client.connect()

    eve_err_pub = EventErrorPub(m_client, cfg.dpu.DPU_ID)

    # Create class object
    dpu_cm = DpuCm(cfg, m_client, c_client, eve_err_pub)

    signal.signal(signal.SIGINT, dpu_cm.signal_handler)

    # Subscribe topics
    dpu_cm.sub_topic()

    dpu_cm.conn_ok = False
    prog_start = True
    disconnect_count = 0
    check_timer = 10
    resp_str = ''
    if sys.platform.startswith('win32'):
        ping_cmd = ['ping', '-n', '3', '8.8.8.8']
        resp_str = '(0% loss)'
    else:
        ping_cmd = ['ping', '-q', '-c', '3', '8.8.8.8']
        resp_str = ', 0% packet loss'

    while True:
        try:
            # every 3 minutes, check communication
            time.sleep(check_timer)
            res = subprocess.Popen(ping_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            outmsg = res.stdout.read().decode()
            errmsg = res.stderr.read().decode()
            if errmsg == '' and (outmsg.find(resp_str) != -1):
                Log.logger.warning('Ping Success: Internet Connectivity OK')
                disconnect_count = 0
                check_timer = 180
                if not dpu_cm.conn_ok:
                    Log.logger.warning("Internet Communication Successful")
                    eve_err_pub.publish_event_info("cm", "CM-EVENT-001", "Internet Communication Successful")
                    dpu_cm.conn_ok = True
                prog_start = False
            else:
                Log.logger.warning(f'ping failed- Ping output\n{outmsg}\nError Msg:\n {errmsg}')
                check_timer = 10
                disconnect_count = disconnect_count + 1
                if (prog_start or dpu_cm.conn_ok) and disconnect_count > 2:
                    Log.logger.warning(f"CM-ERROR-001: No response from Server")
                    if dpu_cm.trig_flag:
                        Log.logger.warning("CM-ERROR-001: Internet Disconnected. Delay in SMS & uploading train data.")
                        eve_err_pub.publish_error_info(
                            "cm", "CM-ERROR-001", EventErrorPub.WARNING,
                            "Internet Disconnected during train movement. "
                            "There will be delay in receiving SMS and uploading train data. "
                            "Check Internet Link"
                        )
                    else:
                        Log.logger.warning("CM-ERROR-001: No response from Server. Internet failed with no train movement.")
                        eve_err_pub.publish_error_info(
                            "cm", "CM-ERROR-001", EventErrorPub.WARNING,
                            "No response from server. Internet failed when there is no train movement. "
                            "Check Internet link"
                        )
                    dpu_cm.conn_ok = False
                    disconnect_count = 0
                    prog_start = False
        except KeyboardInterrupt:
            Log.logger.error(f'Keyboard Interrupt occurred. Exiting the program')
            sys.exit(0)
        except Exception as ex:
            Log.logger.error(f'Exception occurred. {ex}', exc_info=True)

