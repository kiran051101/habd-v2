'''
*****************************************************************************
* File        : rb-ntp.py
* Module      : habd_pm
* Version     : 1.0
* Date        : 28/04/2025
* Description : Time Synchronization Publisher Module
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ----------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*****************************************************************************
'''

import time
from datetime import datetime
import paho.mqtt.client as mqtt

try:
    from zoneinfo import ZoneInfo  
except ImportError:
    from pytz import timezone as ZoneInfo 

BROKER = 'localhost'
TOPIC = 'ntp/sync'

client = mqtt.Client()

def publish_time():
    while True:
        ist_time = datetime.utcnow().replace(tzinfo=ZoneInfo('UTC')).astimezone(ZoneInfo('Asia/Kolkata'))
        time_str = ist_time.strftime('%Y-%m-%d %H:%M:%S')
        client.publish(TOPIC, time_str)
        print(f"[Server] Published IST time: {time_str}")
        time.sleep(1)

if __name__ == '__main__':
    client.connect(BROKER, 1883, 60)
    client.loop_start()
    try:
        publish_time()
    except KeyboardInterrupt:
        client.loop_stop()
        print("Server stopped.")

