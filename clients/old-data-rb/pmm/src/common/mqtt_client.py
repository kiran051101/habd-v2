import sys
import paho.mqtt.client as mqtt
import threading
import time
from collections import deque

from pmm_log import Log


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
        if Log.logger is None:
            Log()
        self.client = mqtt.Client(client_id, clean_session=True, userdata=None)
        Log.logger.info('{}: Connecting to Broker IP: {}  portNo: {} client_id: {}'.format(self.name, ip_addr, port, client_id))

    def __del__(self):
        Log.logger.info('{}: Destructor is called client_id: {}'.format(self.name, self.client_id))
        if self.is_connected:
            Log.logger.info('{}: Disconnect MQTT Client'.format(self.name))
            self.client.disconnect()

    def connect(self):
        try:
            self.setup_pre_con_params()
            self.client.connect(self.broker_ip, self.broker_port, 60)
            self.client.loop_start()
            while not self.is_connected and not self.con_error:
                pass
            if self.is_connected:
                Log.logger.warning('{}: ***** CONNECT MQTT broker : {}  Success *****'.format(self.name, self.broker_ip))
                self.setup_post_con_params()
                self.thread_started = False
            if self.con_error:
                Log.logger.error('{}: ***** Unable to CONNECT to  MQTT broker : {} Retrying ******'.format(self.name, self.broker_ip))
                if not self.thread_started:
                    self.start_reconnect_th()
        except Exception as ex:
            Log.logger.exception('***** Unable to CONNECT broker : {}-{} Retrying. {}'.format(self.name, self.broker_ip, ex))
            if not self.thread_started:
                self.start_reconnect_th()

    def setup_pre_con_params(self):
        self.client.loop_stop()
        self.is_connected = False
        self.con_error = False
        self.manual_discon = False
        self.client.on_connect = self.on_con
        self.client.on_disconnect = self.on_discon
        self.client.on_message = self.on_msg
        if self.user_name != '':
            self.client.username_pw_set(self.user_name, self.pwd)
        self.client.will_set('WILL_{}'.format(self.client_id), 'Client Dead')

    def setup_post_con_params(self):
        for topic in self.sub_cbak_fn:
            Log.logger.info('{}: Post Connection Subscribing: {}'.format(self.name, topic))
            self.client.subscribe(topic)
            self.client.message_callback_add(topic, self.sub_cbak_fn[topic])
        while len(self.pub_msg_queue) > 0:
            pub_msg = self.pub_msg_queue.popleft()
            try:
                self.client.publish(pub_msg[0], pub_msg[1])
                Log.logger.info('{}: Post Connection - Publish : {}, {}'.format(self.name, pub_msg[0], pub_msg[1]))
            except Exception as ex:
                self.pub_msg_queue.appendleft(pub_msg)
                Log.logger.exception('{}: *** Post Connection {} Pub Failed Exception: {}***'.format(self.name, self.broker_ip, ex))
                break

    def start_reconnect_th(self):
        self.thread_started = True
        self.thread_quit = False
        Log.logger.warning('{}: *** Starting reconnect Thread Broker: {}  ***'.format(self.name, self.broker_ip))
        self.client.loop_stop()
        if self.is_connected:
            self.client.disconnect()
            time.sleep(5)
            self.is_connected = False
        self.th = threading.Thread(target=self.reconnect, args=())
        self.th.daemon = True
        self.th.start()

    def reconnect(self):
        try:
            self.client.reinitialise(self.client_id, clean_session=True, userdata=None)
            self.setup_pre_con_params()
        except Exception as ex:
            Log.logger.exception('***** {}-{}: Failed reinitialize  MQTT broker *****\nException: {}'.format(self.name, self.broker_ip, ex))
        while not self.is_connected and not self.thread_quit:
            time.sleep(10)
            try:
                Log.logger.warning('{}: ***** Trying to RECONNECT to  MQTT broker : {}  *****'.format(self.name, self.broker_ip))
                self.client.connect(self.broker_ip, self.broker_port, 60)
                self.client.loop_start()
                while not self.is_connected and not self.con_error and not self.thread_quit:
                    pass
                if self.is_connected:
                    Log.logger.warning('{}: ***** RECONNECT MQTT broker : {}  Success *****'.format(self.name, self.broker_ip))
                    self.setup_post_con_params()
                    self.thread_started = False
            except:
                Log.logger.error('{}: ***** Unable to RECONNECT to  MQTT broker : {} *****'.format(self.name, self.broker_ip))
        Log.logger.info('{}: Exiting the reconnect thread  MQTT broker : {} client_id: {}'.format(self.name, self.broker_ip, self.client_id))

    def disconnect(self):
        Log.logger.info('{}: In disconnect fn loop stop'.format(self.name))
        self.manual_discon = True
        self.client.loop_stop()
        if self.is_connected:
            Log.logger.info('{}: In disconnect fn calling disconnect'.format(self.name))
            self.client.disconnect()
            Log.logger.info('{}: In disconnect fn After disconnect'.format(self.name))
            time.sleep(5)
            self.is_connected = False
            Log.logger.info('{}: Disconnected  MQTT broker : {} client_id: {}'.format(self.name, self.broker_ip, self.client_id))
        else:
            if self.thread_started:
                # exit the thread
                self.thread_quit = True
            Log.logger.info(
                '{}: Already Disconnected  MQTT broker : {} client_id: {}'.format(self.name, self.broker_ip, self.client_id))
        self.sub_cbak_fn = {}
        self.pub_msg_queue = deque()


    def on_con(self, client, user_data, flags, rc):
        if rc == 0:
            errtext = "Connection successful"
        elif rc == 1:
            errtext = "Connection refused: Unacceptable protocol version"
        elif rc == 2:
            errtext = "Connection refused: Identifier rejected"
        elif rc == 3:
            errtext = "Connection refused: Server unavailable"
        elif rc == 4:
            errtext = "Connection refused: Bad user name or password"
        elif rc == 5:
            errtext = "Connection refused: Not authorized"
        else:
            errtext = "Connection refused: Unknown reason"
        if rc == 0:
            Log.logger.info('{}: Broker: {} Connect Result: {}'.format(self.name, self.broker_ip, errtext))
            self.is_connected = True
            self.con_error = False
        else:
            Log.logger.error('{}: Broker: {} Connect Result: {}'.format(self.name, self.broker_ip, errtext))
            self.is_connected = False
            self.con_error = True

    def on_discon(self, client, user_data, rc):
        if not self.manual_discon:
            self.is_connected = False
            Log.logger.critical(
                '{}: ***** Unexpectedly DISCONNECTED - MQTT broker : {} Retrying *****'.format(self.name, self.broker_ip))
            Log.logger.critical(
                '{}: ***** self.is_connected flag = {} *****'.format(self.name, self.is_connected))
            if not self.thread_started:
                self.start_reconnect_th()
        else:
            self.manual_discon = False
            Log.logger.info('{}: in on_discon fn Broker: {} Manual Disconnection'.format(self.name, self.broker_ip))

    def on_msg(self, in_client, user_data, message):
        Log.logger.info('{}: Received Message from Broker: {}'.format(self.name, self.broker_ip))
        Log.logger.info('\n{}: topic: {} \nmessage: {}\nQoS: {} \
                        \nUser data : {}'.format(self.name, message.topic, message.payload, message.qos, user_data))

    def pub(self, topic, msg):
        self.pub_msg_queue.append((topic, msg))
        if self.is_connected:
            while len(self.pub_msg_queue) > 0:
                pub_msg = self.pub_msg_queue.popleft()
                try:
                    self.client.publish(pub_msg[0], pub_msg[1])
                    Log.logger.info('Publish : {},  {}'.format(pub_msg[0], pub_msg[1]))
                except:
                    self.pub_msg_queue.appendleft(pub_msg)
                    break
        else:
            Log.logger.warning('{}: Broker not connected - Queuing Publish : topic = {} Message = {}'.format(self.name, topic, msg))

    def sub(self, topic, call_back_fn):
        if self.is_connected:
            self.client.subscribe(topic)
            self.client.message_callback_add(topic, call_back_fn)
            Log.logger.info('{}: Subscribe : topic = {} Success'.format(self.name, topic))
        else:
            Log.logger.info('{}: Broker not connected - Unable to Subscribe : topic = {}'.format(self.name, topic))
        self.sub_cbak_fn[topic] = call_back_fn

    def signal_handler(self, signal, frame):
        if self.is_connected:
            self.client.disconnect()
        Log.logger.info('Program Terminated by kill or ctrl-c signal: {}'.format(signal))
        sys.exit(0)


class TestSub:

    def test_sub_fn(self, in_client, user_data, message):
        Log.logger.info('In Sub Function:\nTopic: {} Message: {}\n'.format(message.topic, str(message.payload.decode("utf-8"))))


if __name__ == '__main__':
    my_log = Log()
    mqtt_client = MqttClient("192.168.0.105", 1883, "Simulator", '', '', 'Name1')
    mqtt_client.connect()
    tst_sub = TestSub()
    mqtt_client.pub("Test", "In Main")
    mqtt_client.sub("sub", tst_sub.test_sub_fn)
    mqtt_client.disconnect()
    mqtt_client = MqttClient("192.168.0.105", 1883, "Simulator", '', '', 'Name2')
    mqtt_client.connect()
    mqtt_client.pub("Test123", "In Main 123")
    mqtt_client.sub("sub", tst_sub.test_sub_fn)
    counter = 0
    while True:
        time.sleep(10)
        mqtt_client.pub('Test-{}'.format(counter), 'In Loop : {}'.format(counter))
        # print('waiting')
        counter = counter + 1
    sys.exit(0)
