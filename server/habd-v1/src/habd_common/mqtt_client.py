'''
*****************************************************************************
* File        : mqtt_client.py
* Module      : habd_common
* Version     : 1.5
* Date        : 28/04/2025
* Description : HABD MQTT Client Class
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ------------------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*   1.1       24/10/2025  Updated    Fixed MQTT version compatibility
*   1.2       24/10/2025  Updated    Improved connection stability
*   1.3       24/10/2025  Updated    Fixed constant reconnection issues
*   1.4       24/10/2025  Updated    Fixed reinitialise parameter issue
*   1.5       24/10/2025  Updated    Complete fix for reinitialise bug
*****************************************************************************
'''

import sys
import paho.mqtt.client as mqtt
import threading
import time
import socket
import ssl
from collections import deque

from habd_log import *

class MqttClient:

    def __init__(self, ip_addr, port, client_id, username='', password='', name='MQTT'):
        self.name = name
        self.broker_ip = ip_addr
        self.broker_port = port
        self.client_id = client_id
        self.user_name = username
        self.pwd = password
        self.sub_cbak_fn = {}
        self.pub_msg_queue = deque()
        self.is_connected = False
        self.con_error = False
        self.retry = False
        self.thread_started = False
        self.thread_quit = False
        self.th = None
        self.manual_discon = False
        self.reconnect_delay = 5
        self.max_reconnect_delay = 60
        self.connection_timeout = 30
        self.keepalive = 60
        
        if Log.logger is None:
            Log()
        
        # Create MQTT client with compatibility
        try:
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id, clean_session=True, userdata=None)
        except AttributeError:
            self.client = mqtt.Client(client_id, clean_session=True, userdata=None)
            
        Log.logger.info('{}: Connecting to Broker IP: {} port: {} client_id: {}'.format(self.name, ip_addr, port, client_id))

    def __del__(self):
        Log.logger.info('{}: Destructor called for client_id: {}'.format(self.name, self.client_id))
        self.disconnect()

    def connect(self):
        try:
            self.setup_pre_con_params()
            
            # Set connection timeout
            self.client.connect(self.broker_ip, self.broker_port, keepalive=self.keepalive)
            self.client.loop_start()
            
            # Wait for connection with timeout
            timeout = self.connection_timeout
            start_time = time.time()
            while not self.is_connected and not self.con_error and (time.time() - start_time) < timeout:
                time.sleep(0.1)
                
            if self.is_connected:
                Log.logger.warning('{}: CONNECT MQTT broker: {} Success'.format(self.name, self.broker_ip))
                self.setup_post_con_params()
                self.thread_started = False
                self.reconnect_delay = 5
                return True
            else:
                Log.logger.error('{}: Unable to CONNECT to MQTT broker: {}'.format(self.name, self.broker_ip))
                if not self.thread_started:
                    self.start_reconnect_th()
                return False
                    
        except socket.gaierror as e:
            Log.logger.critical('{}: DNS resolution failed for {}: {}'.format(self.name, self.broker_ip, e))
            if not self.thread_started:
                self.start_reconnect_th()
            return False
        except Exception as ex:
            Log.logger.exception('{}: Unable to CONNECT broker: {} Error: {}'.format(self.name, self.broker_ip, ex))
            if not self.thread_started:
                self.start_reconnect_th()
            return False

    def setup_pre_con_params(self):
        if hasattr(self.client, 'loop_stop'):
            self.client.loop_stop()
            
        self.is_connected = False
        self.con_error = False
        self.manual_discon = False
        
        # Set callbacks
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        
        # Authentication
        if self.user_name:
            self.client.username_pw_set(self.user_name, self.pwd)
        
        # Connection settings for stability
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        
        # Last will testament
        self.client.will_set(f'habd/{self.client_id}/status', 'offline', qos=1, retain=True)

    def _on_connect(self, client, userdata, flags, rc, *args):
        """Handle connection result"""
        if rc == 0:
            self.is_connected = True
            self.con_error = False
            Log.logger.info('{}: Broker: {} Connected successfully'.format(self.name, self.broker_ip))
            # Publish online status
            try:
                client.publish(f'habd/{self.client_id}/status', 'online', qos=1, retain=True)
            except:
                pass
        else:
            self.is_connected = False
            self.con_error = True
            error_messages = {
                1: "Unacceptable protocol version",
                2: "Identifier rejected", 
                3: "Server unavailable",
                4: "Bad username or password",
                5: "Not authorized"
            }
            error_msg = error_messages.get(rc, f"Unknown error {rc}")
            Log.logger.error('{}: Broker: {} Connection failed: {}'.format(self.name, self.broker_ip, error_msg))

    def _on_disconnect(self, client, userdata, rc, *args):
        """Handle disconnection"""
        if not self.manual_discon:
            self.is_connected = False
            Log.logger.warning('{}: Disconnected from broker: {}'.format(self.name, self.broker_ip))
            if not self.thread_started:
                self.start_reconnect_th()
        else:
            Log.logger.info('{}: Manual disconnection from broker: {}'.format(self.name, self.broker_ip))

    def _on_message(self, client, userdata, message):
        """Handle incoming messages"""
        Log.logger.debug('{}: Received message on topic: {}'.format(self.name, message.topic))

    def setup_post_con_params(self):
        """Resubscribe to topics after reconnection"""
        for topic in self.sub_cbak_fn:
            try:
                self.client.subscribe(topic)
                self.client.message_callback_add(topic, self.sub_cbak_fn[topic])
                Log.logger.debug('{}: Resubscribed to: {}'.format(self.name, topic))
            except Exception as e:
                Log.logger.error('{}: Failed to resubscribe to {}: {}'.format(self.name, topic, e))
        
        # Process queued messages
        while self.pub_msg_queue:
            topic, message = self.pub_msg_queue.popleft()
            try:
                self.client.publish(topic, message)
                Log.logger.debug('{}: Sent queued message to: {}'.format(self.name, topic))
            except Exception as e:
                Log.logger.error('{}: Failed to send queued message to {}: {}'.format(self.name, topic, e))
                self.pub_msg_queue.appendleft((topic, message))
                break

    def start_reconnect_th(self):
        """Start reconnection thread"""
        if self.thread_started:
            return
            
        self.thread_started = True
        self.thread_quit = False
        Log.logger.warning('{}: Starting reconnection thread for broker: {}'.format(self.name, self.broker_ip))
        
        if hasattr(self.client, 'loop_stop'):
            self.client.loop_stop()
            
        self.th = threading.Thread(target=self.reconnect_worker, daemon=True, name=f"MQTT-Reconnect-{self.client_id}")
        self.th.start()

    def reconnect_worker(self):
        """Reconnection worker thread"""
        attempt = 0
        max_attempts = 10
        
        while not self.is_connected and not self.thread_quit and attempt < max_attempts:
            attempt += 1
            
            # Exponential backoff
            delay = min(self.reconnect_delay * (2 ** (attempt - 1)), self.max_reconnect_delay)
            Log.logger.info('{}: Reconnect attempt {} in {} seconds'.format(self.name, attempt, delay))
            time.sleep(delay)
            
            try:
                # COMPLETE FIX: Create a completely new client instance instead of reinitialise
                try:
                    # For newer paho-mqtt versions
                    self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, self.client_id, clean_session=True, userdata=None)
                except AttributeError:
                    # For older versions
                    self.client = mqtt.Client(self.client_id, clean_session=True, userdata=None)
                
                self.setup_pre_con_params()
                
                Log.logger.info('{}: Attempting reconnect (attempt {})'.format(self.name, attempt))
                self.client.connect(self.broker_ip, self.broker_port, keepalive=self.keepalive)
                self.client.loop_start()
                
                # Wait for connection
                timeout = 15
                start_time = time.time()
                while not self.is_connected and not self.con_error and not self.thread_quit and (time.time() - start_time) < timeout:
                    time.sleep(0.1)
                    
                if self.is_connected:
                    Log.logger.warning('{}: Reconnected successfully on attempt {}'.format(self.name, attempt))
                    self.setup_post_con_params()
                    self.thread_started = False
                    break
                else:
                    Log.logger.error('{}: Reconnect attempt {} failed'.format(self.name, attempt))
                    
            except Exception as e:
                Log.logger.error('{}: Reconnect attempt {} error: {}'.format(self.name, attempt, e))
        
        if not self.is_connected:
            if attempt >= max_attempts:
                Log.logger.critical('{}: Maximum reconnection attempts reached'.format(self.name))
            self.thread_started = False
            
        Log.logger.info('{}: Reconnection thread finished'.format(self.name))

    def disconnect(self):
        """Disconnect from broker"""
        Log.logger.info('{}: Disconnecting from broker'.format(self.name))
        self.manual_discon = True
        self.thread_quit = True
        
        if hasattr(self.client, 'loop_stop'):
            self.client.loop_stop()
            
        if self.is_connected:
            try:
                self.client.disconnect()
                time.sleep(1)
            except:
                pass
            self.is_connected = False
            
        self.sub_cbak_fn.clear()
        self.pub_msg_queue.clear()
        Log.logger.info('{}: Disconnected successfully'.format(self.name))

    def pub(self, topic, msg):
        """Publish message"""
        if self.is_connected:
            try:
                self.client.publish(topic, msg)
                Log.logger.debug('{}: Published to: {}'.format(self.name, topic))
            except Exception as e:
                Log.logger.error('{}: Publish failed to {}: {}'.format(self.name, topic, e))
                self.pub_msg_queue.append((topic, msg))
        else:
            Log.logger.warning('{}: Queueing message for {} (not connected)'.format(self.name, topic))
            self.pub_msg_queue.append((topic, msg))

    def sub(self, topic, call_back_fn):
        """Subscribe to topic"""
        self.sub_cbak_fn[topic] = call_back_fn
        
        if self.is_connected:
            try:
                self.client.subscribe(topic)
                self.client.message_callback_add(topic, call_back_fn)
                Log.logger.info('{}: Subscribed to: {}'.format(self.name, topic))
            except Exception as e:
                Log.logger.error('{}: Subscribe failed to {}: {}'.format(self.name, topic, e))
        else:
            Log.logger.info('{}: Queueing subscription to: {}'.format(self.name, topic))

    def signal_handler(self, signal, frame):
        """Handle termination signals"""
        self.disconnect()
        Log.logger.info('{}: Program terminated by signal'.format(self.name))
        sys.exit(0)
