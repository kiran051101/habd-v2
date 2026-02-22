'''
*****************************************************************************
* File        : habd_dlm_main.py
* Module      : habd_dlm
* Version     : 2.0 (DATA COMPLETION MONITORING)
* Date        : 20/12/2025
* Description : HABD DLM with completion tracking and status monitoring
* Change Log  :
*   2.0       20/12/2025  NEW       Completion tracking, status monitoring
*   1.9       13/11/2025  FIXED     Health update on DPU_ID change
*****************************************************************************
'''

import time
import json
import sys
import os
import argparse
import threading
sys.path.append("..")

from habd_log import Log
from habd_model import TrainProcessedInfo, TrainConsolidatedInfo, EventInfo, ErrorInfo, HealthInfo
from habd_api import HabdAPI
from habd_dlm_conf import HabdDlmConfRead
from mqtt_client import *
from datetime import datetime
from json_checker import Checker
from json_checker.core.exceptions import MissKeyCheckerError
from habd_health import Health
from habd_event_error_pub import EventErrorPub
sys.path.insert(1, "/home/lab/habd-v1/src/habd_dlm/src/habd_common")


schema = {
    "COMMENT": str,
}
checker = Checker(schema)


class DualMQTTPublisher:
    """Handles dual publishing to both local and cloud MQTT brokers"""
    
    def __init__(self, local_client, cloud_client, dpu_id):
        self.local_client = local_client
        self.cloud_client = cloud_client
        self.dpu_id = dpu_id
        
    def publish_to_both(self, topic, payload, retain=False):
        """Publish message to both local and cloud brokers"""
        try:
            if isinstance(payload, str):
                payload_dict = json.loads(payload)
            else:
                payload_dict = payload.copy()
                
            payload_dict['dpu_id'] = self.dpu_id
            final_payload = json.dumps(payload_dict)
            
            if self.local_client:
                self.local_client.publish(topic, final_payload, retain=retain)
                
            if self.cloud_client:
                self.cloud_client.publish(topic, final_payload, retain=retain)
                
        except Exception as e:
            Log.logger.error(f"Error in dual publishing: {e}")
            
    def update_dpu_id(self, new_dpu_id):
        """Update DPU_ID for publisher"""
        self.dpu_id = new_dpu_id


class DLMSub:
    def __init__(self, db_api_obj, habd_health_cls_obj, dpu_id, dual_publisher):
        self.habd_api = db_api_obj
        self.habd_health = habd_health_cls_obj
        self.dpu_id = dpu_id
        self.dual_publisher = dual_publisher
        self.current_subscriptions = set()

    def _get_dpu_specific_topic(self, base_topic):
        """Get DPU-specific topic name"""
        return f"{base_topic}/{self.dpu_id}"

    def subscribe_to_dpu_topics(self, local_mqtt_client, cloud_mqtt_client=None):
        """Subscribe to DPU-specific topics"""
        try:
            self.unsubscribe_all(local_mqtt_client, cloud_mqtt_client)
            
            topics = [
                "habd_pm/train_consolidated_info",
                "habd_pm/train_processed_info", 
                "habd/habd_info",
                "dpu_pm/event_info",
                "dpu_pm/error_info",
                "habd_pm/rake_info",
                "dpu_pm/health_info"
            ]
            
            for topic in topics:
                local_mqtt_client.sub(topic, self.get_callback_for_topic(topic))
                self.current_subscriptions.add(("local", topic))
                
                dpu_topic = self._get_dpu_specific_topic(topic)
                local_mqtt_client.sub(dpu_topic, self.get_callback_for_topic(topic))
                self.current_subscriptions.add(("local", dpu_topic))
                
            if cloud_mqtt_client:
                for topic in topics:
                    cloud_mqtt_client.sub(topic, self.get_callback_for_topic(topic))
                    self.current_subscriptions.add(("cloud", topic))
                    
                    dpu_topic = self._get_dpu_specific_topic(topic)
                    cloud_mqtt_client.sub(dpu_topic, self.get_callback_for_topic(topic))
                    self.current_subscriptions.add(("cloud", dpu_topic))
                
        except Exception as e:
            Log.logger.error(f"Error subscribing to DPU topics: {e}")

    def unsubscribe_all(self, local_mqtt_client, cloud_mqtt_client=None):
        """Unsubscribe from all current topics"""
        try:
            for broker_type, topic in list(self.current_subscriptions):
                if broker_type == "local" and local_mqtt_client:
                    local_mqtt_client.unsubscribe(topic)
                elif broker_type == "cloud" and cloud_mqtt_client:
                    cloud_mqtt_client.unsubscribe(topic)
                self.current_subscriptions.remove((broker_type, topic))
        except Exception as e:
            Log.logger.error(f"Error unsubscribing from topics: {e}")

    def get_callback_for_topic(self, topic):
        callbacks = {
            "habd_pm/train_processed_info": self.dpu_pm_tpd_sub_fn,
            "habd_pm/train_consolidated_info": self.dpu_pm_tcd_sub_fn,
            "habd/habd_info": self.dpu_pm_habd_info_sub_fn,
            "habd_pm/rake_info": self.dpu_pm_rake_info_sub_fn,
            "dpu_pm/event_info": self.dpu_event_sub_fn,
            "dpu_pm/error_info": self.dpu_error_sub_fn,
            "dpu_pm/health_info": self.dpu_health_sub_fn
        }
        return callbacks.get(topic, self.default_callback)

    def default_callback(self, client, userdata, msg):
        """Default callback for unhandled topics"""
        Log.logger.warning(f"Unhandled topic: {msg.topic}")

    def update_dpu_id(self, new_dpu_id, local_mqtt_client, cloud_mqtt_client=None):
        """Update DPU_ID and resubscribe"""
        try:
            Log.logger.info(f"Updating DPU_ID from {self.dpu_id} to {new_dpu_id}")
            self.dpu_id = new_dpu_id
            self.habd_api.dpu_id = new_dpu_id
            self.habd_health.dpu_id = new_dpu_id
            self.dual_publisher.update_dpu_id(new_dpu_id)
            self.subscribe_to_dpu_topics(local_mqtt_client, cloud_mqtt_client)
            
        except Exception as e:
            Log.logger.error(f"Error updating DPU_ID: {e}")

    def dpu_pm_tpd_sub_fn(self, client, userdata, msg):
        """Process train processed info"""
        try:
            payload = msg.payload.decode("utf-8")
            Log.logger.info(f'train_processed_info received')
            
            data_dict = json.loads(payload)
            if 'dpu_id' not in data_dict or data_dict['dpu_id'] != self.dpu_id:
                data_dict['dpu_id'] = self.dpu_id
                payload = json.dumps(data_dict)
            
            self.habd_api.process_train_processed_info(payload)
            
        except Exception as e:
            Log.logger.error(f'Error processing train processed info: {e}')

    def dpu_pm_tcd_sub_fn(self, client, userdata, msg):
        """Process train consolidated info"""
        try:
            payload = msg.payload.decode("utf-8")
            Log.logger.info(f'train_consolidated_info received')
        
            data_dict = json.loads(payload)
            if 'dpu_id' not in data_dict or data_dict['dpu_id'] != self.dpu_id:
                data_dict['dpu_id'] = self.dpu_id
            
            required_fields = {
                'rake_id': ' ',
                'engine_wagon_id': ''
            }
        
            for field, default_value in required_fields.items():
                if field not in data_dict:
                    data_dict[field] = default_value
            
            payload = json.dumps(data_dict)
            self.habd_api.insert_train_consolidated_info(payload)
        
        except Exception as e:
            Log.logger.error(f'Error processing train consolidated info: {e}')

    def dpu_pm_habd_info_sub_fn(self, client, userdata, msg):
        """Process HABD temperature info - NO AUTO-MATCH"""
        try:
            payload = msg.payload.decode("utf-8")
            Log.logger.warning(f'habd_info (temperatures) received')
        
            data_dict = json.loads(payload)
            data_dict['dpu_id'] = self.dpu_id
        
            # REMOVED AUTO-MATCH: Now requires exact train_id match
            self.habd_api.insert_habd_temp_info(json.dumps(data_dict))
            
        except Exception as e:
            Log.logger.error(f'Error processing HABD info: {e}')

    def dpu_pm_rake_info_sub_fn(self, client, userdata, msg):
        """Process rake info"""
        try:
            payload = msg.payload.decode("utf-8")
            data_dict = json.loads(payload)
            data_dict['dpu_id'] = self.dpu_id
            
            self.habd_api.process_rake_info(json.dumps(data_dict))
            
        except Exception as e:
            Log.logger.error(f'Rake info error: {e}')

    def dpu_event_sub_fn(self, in_client, user_data, message):
        """Process event info"""
        try:
            payload = message.payload.decode("utf-8")
            data = json.loads(payload)

            if "COMMENT" not in data:
                data["COMMENT"] = ""
            data['dpu_id'] = self.dpu_id

            checker.validate(data)
            self.habd_api.insert_habd_event_info(json.dumps(data))
            self.habd_health.process_health_events(json.dumps(data))
        except Exception as e:
            Log.logger.error(f'Error processing event: {e}')
    
    def dpu_error_sub_fn(self, in_client, user_data, message):
        """Process error info"""
        try:
            payload = message.payload.decode("utf-8")
            data_dict = json.loads(payload)
            if 'dpu_id' not in data_dict or data_dict['dpu_id'] != self.dpu_id:
                data_dict['dpu_id'] = self.dpu_id
                payload = json.dumps(data_dict)
                
            self.habd_api.insert_habd_error_info(payload)
            self.habd_health.process_health_errors(payload)
        except Exception as e:
            Log.logger.error(f'Error processing error: {e}')

    def dpu_health_sub_fn(self, in_client, user_data, message):
        """Process health info"""
        try:
            payload = message.payload.decode("utf-8")
            data_dict = json.loads(payload)
            if 'dpu_id' not in data_dict or data_dict['dpu_id'] != self.dpu_id:
                data_dict['dpu_id'] = self.dpu_id
                payload = json.dumps(data_dict)
                
            self.habd_api.insert_habd_health_info(payload)
        except Exception as e:
            Log.logger.error(f'Error processing health info: {e}')


class StatusMonitor:
    """Monitor and log completion status periodically"""
    
    def __init__(self, habd_api, interval=30):
        self.habd_api = habd_api
        self.interval = interval
        self.running = True
        self.thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.thread.start()
        Log.logger.info(f"StatusMonitor started (interval={interval}s)")
    
    def _monitor_loop(self):
        """Periodic status checking"""
        while self.running:
            time.sleep(self.interval)
            self._log_status()
    
    def _log_status(self):
        """Log current completion status"""
        try:
            status_report = self.habd_api.get_completion_status()
            
            if not status_report:
                return  # No active trains
            
            Log.logger.warning("="*70)
            Log.logger.warning("TRAIN DATA COMPLETION STATUS")
            Log.logger.warning("="*70)
            
            for train_status in status_report:
                train_id = train_status['train_id']
                elapsed = train_status['elapsed']
                missing = train_status['missing']
                axles = train_status['axles']
                temps = train_status['temps']
                
                Log.logger.warning(f"Train: {train_id}")
                Log.logger.warning(f"  Time: {elapsed:.1f}s elapsed")
                Log.logger.warning(f"  Axles: {axles}, Temps: {temps}")
                
                if missing:
                    Log.logger.warning(f"WAITING FOR: {', '.join(missing)}")
                else:
                    Log.logger.warning(f"ALL DATA RECEIVED")
                Log.logger.warning("-"*70)
            
            Log.logger.warning("="*70)
            
        except Exception as e:
            Log.logger.error(f"Error in status monitor: {e}")
    
    def stop(self):
        """Stop monitoring"""
        self.running = False


class DLMController:
    """Main controller with completion tracking"""
    
    def __init__(self):
        self.dpu_id = None
        self.local_mqtt_client = None
        self.cloud_mqtt_client = None
        self.db_api = None
        self.dlm_sub = None
        self.habd_health = None
        self.eve_err_pub = None
        self.dual_publisher = None
        self.status_monitor = None
        self.running = True
        self.config_path = None
        self.last_config_mtime = 0
        self.config_poll_interval = 5

    def initialize_system(self, local_config_path, cloud_config_path=None):
        """Initialize the DLM system"""
        try:
            self.config_path = local_config_path
            
            local_cfg = HabdDlmConfRead()
            local_cfg.read_cfg(local_config_path)
            self.dpu_id = local_cfg.dpu_id
            self.last_config_mtime = os.path.getmtime(local_config_path)
            Log.logger.info(f"Initializing DLM with DPU_ID: {self.dpu_id}")
            
            # Create Local MQTT Client
            self.local_mqtt_client = MqttClient(
                local_cfg.local_mqtt_broker.BROKER_IP_ADDRESS, 
                local_cfg.local_mqtt_broker.PORT, 
                f"habd_dlm_local_{self.dpu_id}",
                local_cfg.local_mqtt_broker.USERNAME, 
                local_cfg.local_mqtt_broker.PASSWORD, 
                f'habd_dlm_local_{self.dpu_id}'
            )
            self.local_mqtt_client.connect()

            # Create Cloud MQTT Client if available
            cloud_cfg = None
            if cloud_config_path and os.path.exists(cloud_config_path):
                cloud_cfg = HabdDlmConfRead()
                cloud_cfg.read_cfg(cloud_config_path)
                
                self.cloud_mqtt_client = MqttClient(
                    cloud_cfg.cloud_mqtt_broker.BROKER_IP_ADDRESS,
                    cloud_cfg.cloud_mqtt_broker.PORT, 
                    f"habd_dlm_cloud_{self.dpu_id}",
                    cloud_cfg.cloud_mqtt_broker.USERNAME, 
                    cloud_cfg.cloud_mqtt_broker.PASSWORD, 
                    f'habd_dlm_cloud_{self.dpu_id}'
                )
                self.cloud_mqtt_client.connect()
                Log.logger.info("Cloud MQTT connected")

            # Initialize dual publisher
            self.dual_publisher = DualMQTTPublisher(self.local_mqtt_client, self.cloud_mqtt_client, self.dpu_id)

            # Initialize database API
            self.db_api = HabdAPI(local_cfg, self.dual_publisher)
            
            # IMPORTANT: Set completion tracker with MQTT publisher BEFORE connecting DB
            self.db_api.set_completion_tracker(self.dual_publisher)
            
            psql_db = self.db_api.connect_database(local_cfg)

            if psql_db:
                try:
                    psql_db.create_tables([TrainProcessedInfo, TrainConsolidatedInfo, EventInfo, ErrorInfo, HealthInfo])
                    Log.logger.info("Database tables created/verified")
                except Exception as e:
                    Log.logger.error(f"Error creating tables: {e}")

            # Initialize EventErrorPub and Health
            self.eve_err_pub = EventErrorPub(self.dual_publisher, self.dpu_id)
            self.habd_health = Health(self.dual_publisher, self.dpu_id, self.eve_err_pub)

            # Create DLMSub instance
            self.dlm_sub = DLMSub(self.db_api, self.habd_health, self.dpu_id, self.dual_publisher)
            self.dlm_sub.subscribe_to_dpu_topics(self.local_mqtt_client, self.cloud_mqtt_client)

            # System reboot info
            self.habd_health.system_reboot_info()

            # Insert initial health info
            try:
                json_health_info = json.dumps(self.habd_health.health_info)
                self.db_api.insert_habd_health_info(json_health_info)
            except Exception as e:
                Log.logger.error(f"Error inserting initial health info: {e}")

            # NEW: Start status monitor
            self.status_monitor = StatusMonitor(self.db_api, interval=30)

            Log.logger.info(f" DLM system initialized successfully")
            Log.logger.info(f"DPU_ID: {self.dpu_id}")
            Log.logger.info(f"Data completion tracking: ENABLED")
            
            return True
            
        except Exception as e:
            Log.logger.error(f"Error initializing DLM system: {e}")
            return False

    def check_config_update(self):
        """Check if config file was modified"""
        if not self.config_path or not os.path.exists(self.config_path):
            return False
        
        try:
            current_mtime = os.path.getmtime(self.config_path)
            if current_mtime > self.last_config_mtime:
                Log.logger.info(f"Config file modified. Re-reading: {self.config_path}")
                self.last_config_mtime = current_mtime
                
                new_cfg = HabdDlmConfRead()
                new_cfg.read_cfg(self.config_path)
                new_dpu_id = new_cfg.dpu_id
                
                if new_dpu_id != self.dpu_id:
                    Log.logger.warning(f"DPU_ID change detected: '{self.dpu_id}' -> '{new_dpu_id}'")
                    return self.change_dpu_id(new_dpu_id)
                    
        except Exception as e:
            Log.logger.error(f"Error checking config update: {e}")
        
        return False

    def change_dpu_id(self, new_dpu_id):
        """Change DPU_ID dynamically"""
        try:
            Log.logger.info(f"Changing DPU_ID from {self.dpu_id} to {new_dpu_id}")
            
            if self.local_mqtt_client:
                self.local_mqtt_client.disconnect()
            
            if self.cloud_mqtt_client:
                self.cloud_mqtt_client.disconnect()
            
            # Reconnect with new DPU_ID
            self.local_mqtt_client = MqttClient(
                "127.0.0.1", 1883,
                f"habd_dlm_local_{new_dpu_id}",
                "", "",
                f'habd_dlm_local_{new_dpu_id}'
            )
            self.local_mqtt_client.connect()
            
            # Update components
            self.dual_publisher.local_client = self.local_mqtt_client
            self.dual_publisher.update_dpu_id(new_dpu_id)
            
            self.eve_err_pub = EventErrorPub(self.dual_publisher, new_dpu_id)
            self.habd_health = Health(self.dual_publisher, new_dpu_id, self.eve_err_pub)
            
            if self.dlm_sub:
                self.dlm_sub.update_dpu_id(new_dpu_id, self.local_mqtt_client, self.cloud_mqtt_client)
            
            self.dpu_id = new_dpu_id
            Log.logger.info(f"DPU_ID changed successfully to {self.dpu_id}")
            return True
            
        except Exception as e:
            Log.logger.error(f"Error changing DPU_ID: {e}")
            return False

    def shutdown(self):
        """Shutdown the DLM system"""
        self.running = False
        
        if self.status_monitor:
            self.status_monitor.stop()
        
        if self.db_api and self.db_api.completion_tracker:
            self.db_api.completion_tracker.stop()
        
        if self.local_mqtt_client:
            self.local_mqtt_client.disconnect()
        if self.cloud_mqtt_client:
            self.cloud_mqtt_client.disconnect()
        
        Log.logger.info("DLM system shutdown complete")


def main():
    """Main function"""
    if Log.logger is None:
        Log('dlm')
        
    Log.logger.info("="*70)
    Log.logger.info(f"START OF HABD DATA LOGGING MODULE : {datetime.now()}")
    Log.logger.info("DATA COMPLETION TRACKING: ENABLED")
    Log.logger.info("="*70)
    
    parser = argparse.ArgumentParser(description="HABD Data Logging Module")
    parser.add_argument("--local_config", type=str, default="/home/l2m/habd-v1/config/habd_dlm.conf", 
                       help="Path to local configuration file")
    parser.add_argument("--cloud_config", type=str, default="",
                       help="Path to cloud configuration file (optional)")
    args = parser.parse_args()

    local_config = args.local_config
    cloud_config = args.cloud_config if args.cloud_config else None

    controller = DLMController()
    controller.cloud_config_path = cloud_config
    
    if not controller.initialize_system(local_config, cloud_config):
        Log.logger.error("Failed to initialize DLM system. Exiting.")
        return

    # Main loop
    last_poll_time = time.time()
    try:
        while controller.running:
            current_time = time.time()
            
            # Poll config every 5 seconds
            if current_time - last_poll_time >= controller.config_poll_interval:
                controller.check_config_update()
                last_poll_time = current_time
            
            time.sleep(1)
            
    except KeyboardInterrupt:
        Log.logger.info("Keyboard Interrupt received. Shutting down...")
    except Exception as e:
        Log.logger.error(f"Unexpected error in main loop: {e}")
    finally:
        controller.shutdown()


if __name__ == '__main__':
    main()
