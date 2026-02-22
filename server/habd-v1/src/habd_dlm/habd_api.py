'''
*****************************************************************************
* File        : habd_api.py
* Module      : habd_dlm
* Version     : 5.1 (IMMEDIATE RETRY ON MISSING DATA)
* Date        : 20/12/2025
* Description : Request missing data immediately, update consolidated temps
*****************************************************************************
'''

import sys
import json
import time
import threading
from datetime import datetime, timedelta
from peewee import *
from habd_model import TrainProcessedInfo, TrainConsolidatedInfo, EventInfo, ErrorInfo, HealthInfo
from habd_dlm_conf import HabdDlmConfRead
from habd_event_error_pub import EventErrorPub
from habd_log import Log
from mqtt_client import *
sys.path.insert(1, "/home/lab/habd-v1/src/habd_dlm/src/habd_common")


class TrainDataCompletionTracker:
    """Track completion and request missing data immediately"""
    
    def __init__(self, mqtt_publisher=None):
        self.trains = {}
        self.lock = threading.Lock()
        self.mqtt_publisher = mqtt_publisher
        self.check_interval = 5  # Check every 5 seconds for missing data
        self.max_wait_time = 60  # Wait max 60 seconds before timeout
        self.max_retries = 3
        self.running = True
        
        # Start background checker
        self.checker_thread = threading.Thread(target=self._background_checker, daemon=True)
        self.checker_thread.start()
        Log.logger.info(" TrainDataCompletionTracker initialized (immediate retry enabled)")
    
    def register_train(self, train_id, dpu_id):
        """Register a new train"""
        with self.lock:
            if train_id in self.trains:
                return
            
            self.trains[train_id] = {
                'dpu_id': dpu_id,
                'start_time': time.time(),
                'last_check_time': time.time(),
                'status': {
                    'train_processed_info': False,
                    'train_consolidated_info': False,
                    'habd_info': False,
                    'rake_info': False
                },
                'retry_count': {
                    'train_processed_info': 0,
                    'train_consolidated_info': 0,
                    'habd_info': 0,
                    'rake_info': 0
                },
                'finalized': False,
                'axle_count': 0,
                'temp_count': 0,
                'rake_id_count': 0,
                'requested_missing': []  # Track what we've requested
            }
            
            Log.logger.warning(f" Registered train {train_id} for completion tracking")
    
    def mark_received(self, train_id, component, axle_count=0, temp_count=0, rake_id_count=0):
        """Mark component as received and check if should finalize"""
        with self.lock:
            if train_id not in self.trains:
                self.register_train(train_id, "UNKNOWN")
            
            train_data = self.trains[train_id]
            train_data['status'][component] = True
            train_data[f'{component}_time'] = time.time()
            
            if axle_count > 0:
                train_data['axle_count'] = axle_count
            if temp_count > 0:
                train_data['temp_count'] = temp_count
            if rake_id_count > 0:
                train_data['rake_id_count'] = rake_id_count
            
            Log.logger.info(f" {train_id}: Received {component}")
            
            # Check if we should request missing data immediately
            self._check_and_request_missing(train_id)
    
    def _check_and_request_missing(self, train_id):
        """Check for missing data and request immediately"""
        if train_id not in self.trains:
            return
        
        train_data = self.trains[train_id]
        
        if train_data['finalized']:
            return
        
        status = train_data['status']
        
        # If we have basic data (processed + consolidated), request temperature immediately
        if status['train_processed_info'] and status['train_consolidated_info']:
            if not status['habd_info']:
                if 'habd_info' not in train_data['requested_missing']:
                    Log.logger.warning(f"  {train_id}: Missing temperatures - REQUESTING NOW")
                    self._request_missing_data(train_id, 'habd_info')
                    train_data['requested_missing'].append('habd_info')
            
            if not status['rake_info']:
                if 'rake_info' not in train_data['requested_missing']:
                    Log.logger.warning(f"  {train_id}: Missing rake_info - REQUESTING NOW")
                    self._request_missing_data(train_id, 'rake_info')
                    train_data['requested_missing'].append('rake_info')
    
    def _request_missing_data(self, train_id, component):
        """Publish request for missing data"""
        if not self.mqtt_publisher:
            return
        
        train_data = self.trains[train_id]
        dpu_id = train_data['dpu_id']
        
        # Map component to request topic
        request_topics = {
            'habd_info': 'habd/request_temp_data',
            'rake_info': 'habd_pm/request_rake_data'
        }
        
        topic = request_topics.get(component)
        if not topic:
            return
        
        request_payload = {
            'train_id': train_id,
            'dpu_id': dpu_id,
            'requested_data': component,
            'ts': time.time()
        }
        
        try:
            self.mqtt_publisher.publish_to_both(topic, request_payload)
            Log.logger.warning(f" REQUESTED: {component} for train {train_id}")
        except Exception as e:
            Log.logger.error(f"Failed to request {component}: {e}")
    
    def _background_checker(self):
        """Check for missing data periodically"""
        while self.running:
            time.sleep(self.check_interval)
            
            with self.lock:
                current_time = time.time()
                trains_to_check = list(self.trains.keys())
            
            for train_id in trains_to_check:
                self._check_train_timeout(train_id, current_time)
    
    def _check_train_timeout(self, train_id, current_time):
        """Check if train should timeout"""
        with self.lock:
            if train_id not in self.trains:
                return
            
            train_data = self.trains[train_id]
            
            if train_data['finalized']:
                return
            
            elapsed = current_time - train_data['start_time']
            
            # Timeout if waited too long
            if elapsed > self.max_wait_time:
                Log.logger.warning(f" TIMEOUT: {train_id} waited {elapsed:.1f}s")
                self._finalize_train(train_id, "timeout")
                return
            
            # Re-request missing data every 10 seconds
            time_since_check = current_time - train_data['last_check_time']
            if time_since_check > 10:
                train_data['last_check_time'] = current_time
                self._check_and_request_missing(train_id)
    
    def _finalize_train(self, train_id, reason):
        """Mark train as finalized"""
        if train_id not in self.trains:
            return
        
        train_data = self.trains[train_id]
        
        if train_data['finalized']:
            return
        
        train_data['finalized'] = True
        train_data['finalize_time'] = time.time()
        train_data['finalize_reason'] = reason
        
        status = train_data['status']
        missing = [k for k, v in status.items() if not v]
        
        duration = time.time() - train_data['start_time']
        
        Log.logger.warning("="*70)
        Log.logger.warning(f"🏁 FINALIZED: {train_id}")
        Log.logger.warning(f"Reason: {reason}")
        Log.logger.warning(f"Duration: {duration:.1f}s")
        Log.logger.warning(f"Axles: {train_data['axle_count']}")
        Log.logger.warning(f"Temps: {train_data['temp_count']}")
        Log.logger.warning(f"Rake IDs: {train_data['rake_id_count']}")
        
        if missing:
            Log.logger.warning(f"  MISSING: {', '.join(missing)}")
        else:
            Log.logger.warning(f" COMPLETE: All data received")
        
        Log.logger.warning("="*70)
    
    def force_finalize_all_except(self, new_train_id):
        """Finalize all trains except the new one"""
        with self.lock:
            for train_id in list(self.trains.keys()):
                if train_id != new_train_id and not self.trains[train_id]['finalized']:
                    Log.logger.warning(f" New train {new_train_id} arrived, finalizing {train_id}")
                    self._finalize_train(train_id, "new_train_arrived")
    
    def get_status_report(self):
        """Get status of all tracked trains"""
        with self.lock:
            report = []
            for train_id, data in self.trains.items():
                if not data['finalized']:
                    elapsed = time.time() - data['start_time']
                    missing = [k for k, v in data['status'].items() if not v]
                    report.append({
                        'train_id': train_id,
                        'elapsed': elapsed,
                        'missing': missing,
                        'axles': data['axle_count'],
                        'temps': data['temp_count']
                    })
            return report
    
    def cleanup_old_trains(self, max_age_seconds=600):
        """Remove finalized trains older than max_age"""
        with self.lock:
            current_time = time.time()
            to_remove = []
            
            for train_id, data in self.trains.items():
                if data['finalized']:
                    age = current_time - data.get('finalize_time', data['start_time'])
                    if age > max_age_seconds:
                        to_remove.append(train_id)
            
            for train_id in to_remove:
                del self.trains[train_id]
    
    def stop(self):
        self.running = False


class HabdAPI:
    '''HABD Database operations with immediate retry'''
    
    def __init__(self, cfg_obj, mq_client):
        self.mqtt_client = mq_client
        self.event_msg_id = 0
        self.error_msg_id = 0
        self.dpu_id = cfg_obj.dpu_id
        self.dlm_pub = EventErrorPub(mq_client, self.dpu_id)
        self.psql_db = None
        
        # Completion tracker (will set publisher later)
        self.completion_tracker = None
        
    def set_completion_tracker(self, mqtt_publisher):
        """Set up completion tracker with MQTT publisher"""
        self.completion_tracker = TrainDataCompletionTracker(mqtt_publisher)
        
    def connect_database(self, config):
        '''Establish connection with database'''
        try:
            db_name = config.database.DB_NAME
            user = config.database.USER
            password = config.database.PASSWORD
            host = config.database.HOST
            port = 5432
            
            if len(db_name) == 0:
                Log.logger.critical("habd_api: connect_database: database name missing")
                self.dlm_pub.publish_error_info("dlm", "DLM-ERROR-011", EventErrorPub.CRITICAL,
                                                "habd_api: connect_database: database name missing")
            else:
                self.psql_db = PostgresqlDatabase(db_name, user=user, password=password, host=host, port=port)
                if self.psql_db:
                    try:
                        self.psql_db.connect()
                        Log.logger.info(f'habd_api: database connection successful')
                        return self.psql_db
                    except Exception as e:
                        Log.logger.critical(f'habd_api: connect_database: {e}', exc_info=True)
                        self.dlm_pub.publish_error_info("dlm", "DLM-ERROR-012", EventErrorPub.CRITICAL,
                                                        "habd_api: connect_database:" + str(e))
                        sys.exit(1)
                else:
                    return None
        except Exception as e:
            Log.logger.critical(f"habd_api: connect_database: Exception: {e}", exc_info=True)
    
    def _is_valid_temperature(self, temp_val):
        """Check if temperature value is valid"""
        if temp_val is None:
            return False
        try:
            temp = float(temp_val)
            if temp < -50 or temp > 975:
                return False
            return True
        except (ValueError, TypeError):
            return False

    def _is_valid_rake_id(self, rake_id):
        """Check if rake_id is valid"""
        if rake_id is None:
            return False
        if isinstance(rake_id, str):
            rake_id = rake_id.strip()
            if rake_id == '' or rake_id == 'UNKNOWN' or rake_id == 'NULL':
                return False
        if rake_id == 'UNKNOWN' or rake_id == 'NULL':
            return False
        return True

    def process_train_processed_info(self, data):
        """MAIN ENTRY POINT for train_processed_info"""
        Log.logger.warning("=== PROCESSING TRAIN PROCESSED INFO (MAIN ENTRY) ===")
        self.insert_train_processed_info(data)

    def insert_train_processed_info(self, data):
        """Process train processed info"""
        try:
            json_data = json.loads(data)
            
            dpu_id = json_data.get("dpu_id", self.dpu_id)
            train_id = json_data["train_id"]
            timestamp = json_data.get("ts", time.time())
            
            # Register train and finalize old ones
            if self.completion_tracker:
                self.completion_tracker.register_train(train_id, dpu_id)
                self.completion_tracker.force_finalize_all_except(train_id)
            
            Log.logger.warning("="*70)
            Log.logger.warning("RECEIVED train_processed_info PAYLOAD")
            Log.logger.warning(f"Train ID: {train_id}, DPU: {dpu_id}")
            
            axle_ids = json_data["axle_ids"]
            axle_speeds = json_data.get("axle_speeds", [0.0] * len(axle_ids))
            rake_ids = json_data.get("rake_id", [])
            
            has_temps = "temp_lefts" in json_data or "temp_rights" in json_data
            temp_lefts = json_data.get("temp_lefts", [])
            temp_rights = json_data.get("temp_rights", [])
            
            Log.logger.warning(f"Axles: {len(axle_ids)}, Speeds: {len(axle_speeds)}, Rake IDs: {len(rake_ids)}")
            Log.logger.warning(f"Temperatures in payload: {has_temps}")
            
            if rake_ids:
                valid_rake_count = sum(1 for r in rake_ids if self._is_valid_rake_id(r))
                Log.logger.warning(f" Rake IDs: {valid_rake_count}/{len(rake_ids)} valid")
            
            Log.logger.warning("="*70)
            
            inserted_count = 0
            updated_count = 0
            
            for i in range(len(axle_ids)):
                try:
                    axle_id = axle_ids[i]
                    axle_speed = axle_speeds[i] if i < len(axle_speeds) else 0.0
                    
                    rake_id = 'UNKNOWN'
                    if i < len(rake_ids):
                        rake_id_raw = rake_ids[i]
                        if self._is_valid_rake_id(rake_id_raw):
                            rake_id = str(rake_id_raw).strip()
                    
                    left_temp = None
                    right_temp = None
                    temp_difference = None
                    
                    if i < len(temp_lefts) and temp_lefts[i] is not None:
                        if self._is_valid_temperature(temp_lefts[i]):
                            left_temp = float(temp_lefts[i])
                    
                    if i < len(temp_rights) and temp_rights[i] is not None:
                        if self._is_valid_temperature(temp_rights[i]):
                            right_temp = float(temp_rights[i])
                    
                    if left_temp is not None and right_temp is not None:
                        temp_difference = abs(left_temp - right_temp)
                    
                    check_query = """
                    SELECT 1 FROM train_processed_info
                    WHERE train_id = %s AND axle_id = %s AND dpu_id = %s
                    """
                    cursor = self.psql_db.execute_sql(check_query, (train_id, axle_id, dpu_id))
                    exists = cursor.fetchone() is not None
                    
                    if exists:
                        update_query = """
                        UPDATE train_processed_info
                        SET ts = %s,
                            axle_speed = %s,
                            rake_id = %s,
                            left_temp = COALESCE(%s, left_temp),
                            right_temp = COALESCE(%s, right_temp),
                            temp_difference = COALESCE(%s, temp_difference),
                            wheel_status_left = %s,
                            wheel_status_right = %s
                        WHERE train_id = %s AND axle_id = %s AND dpu_id = %s
                        """
                        params = (
                            float(timestamp), float(axle_speed), rake_id,
                            left_temp, right_temp, temp_difference,
                            1, 1, train_id, axle_id, dpu_id
                        )
                        self.psql_db.execute_sql(update_query, params)
                        updated_count += 1
                    else:
                        insert_query = """
                        INSERT INTO train_processed_info
                        (ts, train_id, dpu_id, axle_id, axle_speed, rake_id,
                         left_temp, right_temp, temp_difference,
                         wheel_status_left, wheel_status_right)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """
                        params = (
                            float(timestamp), train_id, dpu_id, axle_id,
                            float(axle_speed), rake_id,
                            left_temp, right_temp, temp_difference, 1, 1
                        )
                        self.psql_db.execute_sql(insert_query, params)
                        inserted_count += 1
                
                except Exception as e:
                    Log.logger.error(f"Failed to process axle {axle_id}: {e}")
            
            Log.logger.warning(f"=== SUMMARY: Inserted={inserted_count}, Updated={updated_count} ===")
            
            # Mark as received
            if self.completion_tracker:
                valid_rake_count = sum(1 for r in rake_ids if self._is_valid_rake_id(r))
                self.completion_tracker.mark_received(
                    train_id, 
                    'train_processed_info',
                    axle_count=len(axle_ids),
                    rake_id_count=valid_rake_count
                )
            
            self._verify_processed_storage_detailed(train_id, dpu_id)
            
        except Exception as e:
            Log.logger.error(f"Error in insert_train_processed_info: {e}", exc_info=True)

    def insert_habd_temp_info(self, data):
        '''Process HABD temperature info - exact train_id match'''
        try:
            json_data = json.loads(data)
            train_id = json_data.get("train_id")
            
            if not train_id:
                Log.logger.error("No train_id in habd_info!")
                return
            
            dpu_id = json_data.get("dpu_id", self.dpu_id)
            
            # Check if train exists
            check_query = "SELECT COUNT(*) FROM train_processed_info WHERE train_id = %s AND dpu_id = %s"
            cursor = self.psql_db.execute_sql(check_query, (train_id, dpu_id))
            count = cursor.fetchone()[0]
            
            if count == 0:
                Log.logger.error(f" Train {train_id} NOT FOUND! Temps cannot be stored.")
                return
            
            Log.logger.warning("="*70)
            Log.logger.warning("=== PROCESSING HABD TEMP INFO ===")
            Log.logger.warning(f"Train ID: {train_id}, DPU: {dpu_id}")
            
            temp_lefts = json_data.get("temp_lefts", [])
            temp_rights = json_data.get("temp_rights", [])
            axle_ids = json_data.get("axle_ids", [])
            
            if len(axle_ids) == 0:
                Log.logger.error("No axle_ids in habd_info!")
                return
            
            Log.logger.warning(f"Axles: {len(axle_ids)}, Temps: L={len(temp_lefts)}, R={len(temp_rights)}")
            Log.logger.warning("="*70)
            
            updated_count = 0
            
            for i in range(len(axle_ids)):
                axle_id = axle_ids[i]
                
                left_temp = None
                right_temp = None
                
                if i < len(temp_lefts):
                    if self._is_valid_temperature(temp_lefts[i]):
                        left_temp = float(temp_lefts[i])
                
                if i < len(temp_rights):
                    if self._is_valid_temperature(temp_rights[i]):
                        right_temp = float(temp_rights[i])
                
                if left_temp is None and right_temp is None:
                    continue
                
                temp_difference = None
                if left_temp is not None and right_temp is not None:
                    temp_difference = abs(left_temp - right_temp)
                
                try:
                    update_query = """
                    UPDATE train_processed_info
                    SET ts = %s,
                        left_temp = COALESCE(%s, left_temp),
                        right_temp = COALESCE(%s, right_temp),
                        temp_difference = CASE
                            WHEN %s IS NOT NULL THEN %s
                            WHEN left_temp IS NOT NULL AND right_temp IS NOT NULL THEN ABS(left_temp - right_temp)
                            ELSE temp_difference
                        END
                    WHERE train_id = %s AND axle_id = %s AND dpu_id = %s
                    """
                    params = (
                        json_data.get("ts", time.time()),
                        left_temp, right_temp,
                        temp_difference, temp_difference,
                        train_id, axle_id, dpu_id
                    )
                    cursor = self.psql_db.execute_sql(update_query, params)
                    
                    if cursor.rowcount > 0:
                        updated_count += 1
                
                except Exception as e:
                    Log.logger.error(f'Failed to update temps for axle {axle_id}: {e}')
            
            Log.logger.warning(f' Updated {updated_count} temperatures')
            
            # Mark as received and update consolidated
            if self.completion_tracker and updated_count > 0:
                self.completion_tracker.mark_received(
                    train_id,
                    'habd_info',
                    temp_count=updated_count
                )
                self.update_consolidated_temperatures(train_id, dpu_id)
            
        except Exception as e:
            Log.logger.critical(f'insert_habd_temp_info: Exception: {e}', exc_info=True)

    def insert_train_consolidated_info(self, data):
        '''Process train consolidated info'''
        try:
            json_data = json.loads(data)
            dpu_id = json_data.get("dpu_id", self.dpu_id)
            train_id = json_data["train_id"]
            
            Log.logger.warning(f'=== PROCESSING CONSOLIDATED INFO ===')
            Log.logger.warning(f'Train ID: {train_id}, DPU: {dpu_id}')
            
            # Calculate max temps from processed info
            max_left_temp = None
            max_right_temp = None
            max_temp_difference = None
            
            try:
                stats_query = """
                SELECT 
                    MAX(left_temp) as max_left,
                    MAX(right_temp) as max_right,
                    MAX(temp_difference) as max_diff
                FROM train_processed_info
                WHERE train_id = %s AND dpu_id = %s
                    AND left_temp IS NOT NULL 
                    AND right_temp IS NOT NULL
                """
                cursor = self.psql_db.execute_sql(stats_query, (train_id, dpu_id))
                result = cursor.fetchone()
                
                if result and result[0] is not None:
                    max_left_temp = result[0]
                    max_right_temp = result[1]
                    max_temp_difference = result[2]
                    Log.logger.warning(f'Max temps calculated: L={max_left_temp}, R={max_right_temp}')
            
            except Exception as e:
                Log.logger.error(f'Error calculating max temps: {e}')
            
            try:
                check_query = "SELECT 1 FROM train_consolidated_info WHERE train_id = %s AND dpu_id = %s"
                cursor = self.psql_db.execute_sql(check_query, (train_id, dpu_id))
                exists = cursor.fetchone() is not None
                
                if exists:
                    update_query = """
                    UPDATE train_consolidated_info
                    SET entry_time = %s,
                        exit_time = %s,
                        total_axles = %s,
                        total_wheels = %s,
                        direction = %s,
                        train_speed = %s,
                        train_type = %s,
                        train_processed = %s,
                        remark = %s,
                        max_left_temp = COALESCE(%s, max_left_temp),
                        max_right_temp = COALESCE(%s, max_right_temp),
                        max_temp_difference = COALESCE(%s, max_temp_difference)
                    WHERE train_id = %s AND dpu_id = %s
                    """
                    params = (
                        json_data.get("train_entry_time"),
                        json_data.get("train_exit_time"),
                        json_data.get("total_axles"),
                        json_data.get("total_wheels"),
                        json_data.get("direction"),
                        json_data.get("train_speed"),
                        json_data.get("train_type"),
                        json_data.get("train_processed"),
                        json_data.get("remark"),
                        max_left_temp, max_right_temp, max_temp_difference,
                        train_id, dpu_id
                    )
                    self.psql_db.execute_sql(update_query, params)
                    Log.logger.warning(f'Updated consolidated info')
                else:
                    insert_query = """
                    INSERT INTO train_consolidated_info
                    (train_id, dpu_id, entry_time, exit_time, total_axles, total_wheels,
                     direction, train_speed, train_type, train_processed, remark,
                     max_left_temp, max_right_temp, max_temp_difference)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """
                    params = (
                        train_id, dpu_id,
                        json_data.get("train_entry_time"),
                        json_data.get("train_exit_time"),
                        json_data.get("total_axles"),
                        json_data.get("total_wheels"),
                        json_data.get("direction"),
                        json_data.get("train_speed"),
                        json_data.get("train_type"),
                        json_data.get("train_processed"),
                        json_data.get("remark"),
                        max_left_temp, max_right_temp, max_temp_difference
                    )
                    self.psql_db.execute_sql(insert_query, params)
                    Log.logger.warning(f'Inserted consolidated info')
                
                # Mark as received
                if self.completion_tracker:
                    self.completion_tracker.mark_received(train_id, 'train_consolidated_info')
                
                self._verify_consolidated_storage(train_id, dpu_id)
                self.train_consolidated_info_mem_mgmt()
                
            except Exception as e:
                Log.logger.error(f'Error storing consolidated info: {e}', exc_info=True)
                
        except Exception as e:
            Log.logger.critical(f'insert_train_consolidated_info: exception: {e}', exc_info=True)

    def process_rake_info(self, data):
        '''Process rake info'''
        try:
            json_data = json.loads(data)
            train_id = json_data["train_id"]
            dpu_id = json_data.get("dpu_id", self.dpu_id)
            
            Log.logger.warning(f'=== RAKE INFO RECEIVED ===')
            Log.logger.warning(f'Train: {train_id}, Rakes: {json_data.get("no_of_rakes", 0)}')
            
            if self.completion_tracker:
                self.completion_tracker.mark_received(train_id, 'rake_info')
            
        except Exception as e:
            Log.logger.error(f'process_rake_info: Exception: {e}')

    def update_consolidated_temperatures(self, train_id, dpu_id):
        '''Update max temperatures in consolidated info IMMEDIATELY after temp update'''
        try:
            stats_query = """
            SELECT 
                MAX(left_temp) as max_left,
                MAX(right_temp) as max_right,
                MAX(temp_difference) as max_diff
            FROM train_processed_info
            WHERE train_id = %s AND dpu_id = %s
                AND left_temp IS NOT NULL 
                AND right_temp IS NOT NULL
            """
            cursor = self.psql_db.execute_sql(stats_query, (train_id, dpu_id))
            result = cursor.fetchone()
            
            if result and result[0] is not None:
                max_left, max_right, max_diff = result
                
                Log.logger.warning(f' Updating consolidated temps: L={max_left:.1f}, R={max_right:.1f}, Diff={max_diff:.1f}')
                
                update_query = """
                UPDATE train_consolidated_info
                SET max_left_temp = %s,
                    max_right_temp = %s,
                    max_temp_difference = %s
                WHERE train_id = %s AND dpu_id = %s
                """
                cursor = self.psql_db.execute_sql(update_query, (max_left, max_right, max_diff, train_id, dpu_id))
                
                if cursor.rowcount > 0:
                    Log.logger.warning(f' Consolidated temps UPDATED successfully')
                    # Verify the update
                    self._verify_consolidated_storage(train_id, dpu_id)
                else:
                    Log.logger.error(f' Failed to update consolidated (no rows affected)')
            else:
                Log.logger.warning(f'No temperature data available yet for {train_id}')
                
        except Exception as e:
            Log.logger.error(f'update_consolidated_temperatures error: {e}')

    def _verify_processed_storage_detailed(self, train_id, dpu_id):
        """Detailed verification"""
        try:
            stats_query = """
            SELECT 
                COUNT(*) as total,
                COUNT(CASE WHEN rake_id IS NOT NULL AND rake_id != 'UNKNOWN' AND rake_id != '' THEN 1 END) as valid_rakes,
                COUNT(CASE WHEN left_temp IS NOT NULL THEN 1 END) as with_left,
                COUNT(CASE WHEN right_temp IS NOT NULL THEN 1 END) as with_right,
                COUNT(CASE WHEN left_temp IS NOT NULL AND right_temp IS NOT NULL THEN 1 END) as with_both
            FROM train_processed_info
            WHERE train_id = %s AND dpu_id = %s
            """
            cursor = self.psql_db.execute_sql(stats_query, (train_id, dpu_id))
            stats = cursor.fetchone()
            
            if stats and stats[0] > 0:
                total, valid_rakes, with_left, with_right, with_both = stats
                
                Log.logger.warning("="*70)
                Log.logger.warning("DATABASE STORAGE VERIFICATION")
                Log.logger.warning(f"Total records: {total}")
                Log.logger.warning(f"Valid rake_ids: {valid_rakes} ({valid_rakes/total*100:.1f}%)")
                Log.logger.warning(f"With left_temp: {with_left} ({with_left/total*100:.1f}%)")
                Log.logger.warning(f"With right_temp: {with_right} ({with_right/total*100:.1f}%)")
                Log.logger.warning(f"With both temps: {with_both} ({with_both/total*100:.1f}%)")
                
                missing_items = []
                if valid_rakes == 0:
                    missing_items.append("rake_ids")
                if with_both < total * 0.5:
                    missing_items.append("temperatures")
                
                if missing_items:
                    Log.logger.warning(f"MISSING: {', '.join(missing_items)}")
                else:
                    Log.logger.warning(f"DATA COMPLETE")
                
                Log.logger.warning("="*70)
                
        except Exception as e:
            Log.logger.error(f"Verification error: {e}")

    def _verify_consolidated_storage(self, train_id, dpu_id):
        """Verify consolidated info storage"""
        try:
            query = """
            SELECT train_id, dpu_id, total_axles, total_wheels,
                   max_left_temp, max_right_temp, max_temp_difference
            FROM train_consolidated_info
            WHERE train_id = %s AND dpu_id = %s
            """
            cursor = self.psql_db.execute_sql(query, (train_id, dpu_id))
            result = cursor.fetchone()
            
            if result:
                Log.logger.warning("="*70)
                Log.logger.warning("CONSOLIDATED INFO STORED:")
                Log.logger.warning(f"Train: {result[0]}, DPU: {result[1]}")
                Log.logger.warning(f"Axles: {result[2]}, Wheels: {result[3]}")
                Log.logger.warning(f"Max temps: L={result[4]}, R={result[5]}, Diff={result[6]}")
                Log.logger.warning("="*70)
                
        except Exception as e:
            Log.logger.error(f"Consolidated verification error: {e}")

    def get_completion_status(self):
        """Get status report from completion tracker"""
        if self.completion_tracker:
            return self.completion_tracker.get_status_report()
        return []

    def train_processed_info_mem_mgmt(self, train_id, dpu_id):
        '''Delete old train_processed_info records'''
        try:
            query = TrainProcessedInfo.delete().where(
                (TrainProcessedInfo.train_id == train_id) &
                (TrainProcessedInfo.dpu_id == dpu_id)
            )
            deleted = query.execute()
            Log.logger.info(f'Deleted {deleted} processed records for {train_id}')
        except Exception as e:
            Log.logger.error(f'train_processed_info_mem_mgmt error: {e}')

    def train_consolidated_info_mem_mgmt(self):
        '''Keep only 5000 consolidated records'''
        try:
            records = (TrainConsolidatedInfo
                      .select(TrainConsolidatedInfo.train_id, TrainConsolidatedInfo.dpu_id)
                      .order_by(TrainConsolidatedInfo.train_id))
            total = len(records)
            
            if total > 5000:
                oldest = records[0]
                query = TrainConsolidatedInfo.delete().where(
                    (TrainConsolidatedInfo.train_id == oldest.train_id) &
                    (TrainConsolidatedInfo.dpu_id == oldest.dpu_id)
                )
                query.execute()
                self.train_processed_info_mem_mgmt(oldest.train_id, oldest.dpu_id)
                if self.completion_tracker:
                    self.completion_tracker.cleanup_old_trains()
        except Exception as e:
            Log.logger.error(f'train_consolidated_info_mem_mgmt error: {e}')

    def event_info_mem_mgmt(self):
        try:
            cutoff = datetime.now() + timedelta(days=-180)
            query = EventInfo.delete().where(fn.to_timestamp(EventInfo.ts) < cutoff)
            deleted = query.execute()
        except Exception as e:
            Log.logger.error(f'event_info_mem_mgmt error: {e}')

    def error_info_mem_mgmt(self):
        try:
            cutoff = datetime.now() + timedelta(days=-180)
            query = ErrorInfo.delete().where(fn.to_timestamp(ErrorInfo.ts) < cutoff)
            deleted = query.execute()
        except Exception as e:
            Log.logger.error(f'error_info_mem_mgmt error: {e}')

    def insert_habd_health_info(self, payload):
        try:
            json_data = json.loads(payload)
            health_info = HealthInfo()
            health_info.ts = json_data.get("ts", time.time())
            health_info.dpu_id = json_data.get("dpu_id", self.dpu_id)
            health_info.msg_id = json_data.get("msg_id", 0)
            health_info.cpu_usage = json_data.get("cpu_usage", 0)
            health_info.memory_usage = json_data.get("memory_usage", 0)
            health_info.disk_usage = json_data.get("disk_usage", 0)
            health_info.temperature = json_data.get("temperature", 0)
            health_info.uptime = json_data.get("uptime", 0)
            health_info.last_reboot = json_data.get("last_reboot", "")
            health_info.save()
        except Exception as e:
            Log.logger.error(f"Error inserting health info: {e}")

    def insert_habd_error_info(self, data):
        try:
            json_data = json.loads(data)
            dpu_id = json_data.get("dpu_id", self.dpu_id)
            error_info = ErrorInfo()
            error_info.ts = json_data["ts"]
            error_info.dpu_id = dpu_id
            error_info.msg_id = json_data.get("msg_id", 0)
            error_info.error_id = json_data.get("error_id", "")
            error_info.error_severity = json_data.get("error_severity", "")
            error_info.error_desc = json_data.get("error_desc", "")
            error_info.save()
            self.error_info_mem_mgmt()
        except Exception as e:
            Log.logger.error(f'insert_habd_error_info error: {e}')

    def insert_habd_event_info(self, data):
        try:
            json_data = json.loads(data)
            dpu_id = json_data.get("dpu_id", self.dpu_id)
            event_info = EventInfo()
            event_info.ts = json_data["ts"]
            event_info.msg_id = json_data.get("msg_id", 0)
            event_info.dpu_id = dpu_id
            event_info.event_id = json_data.get("event_id", "")
            event_info.event_desc = json_data.get("event_desc", "")
            event_info.save()
            self.event_info_mem_mgmt()
        except Exception as e:
            Log.logger.error(f'insert_habd_event_info error: {e}')

    def get_latest_train(self, dpu_id):
        try:
            query = """
            SELECT train_id FROM train_processed_info 
            WHERE dpu_id = %s ORDER BY ts DESC LIMIT 1
            """
            cursor = self.psql_db.execute_sql(query, (dpu_id,))
            row = cursor.fetchone()
            return row[0] if row else None
        except:
            return None
