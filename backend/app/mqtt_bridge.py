import json
import logging
from threading import Event, Thread
from time import time

import paho.mqtt.client as mqtt

from . import camera_upload, config, workflow
from .db import transaction

log = logging.getLogger(__name__)


class MqttBridge:
    def __init__(self):
        self.client = None
        self.stop_requested = Event()
        self.thread = None
        self.image_thread = None

    def start(self):
        if not config.MQTT_HOST:
            return
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config.MQTT_CLIENT_ID,
                                  clean_session=False, manual_ack=True)
        if config.MQTT_TLS:
            self.client.tls_set()
        if config.MQTT_USERNAME:
            self.client.username_pw_set(config.MQTT_USERNAME, config.MQTT_PASSWORD)
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        self.client.connect_async(config.MQTT_HOST, config.MQTT_PORT)
        self.client.loop_start()
        self.stop_requested.clear()
        self.thread = Thread(target=self.send_commands, daemon=True)
        self.thread.start()
        if config.CAMERA_ENABLED and config.CAMERA_TOKEN:
            self.image_thread = Thread(target=camera_upload.process_uploads, args=(self.stop_requested,), daemon=True)
            self.image_thread.start()

    def stop(self):
        self.stop_requested.set()
        if self.thread:
            self.thread.join(timeout=6)
        if self.client:
            self.client.disconnect()
            self.client.loop_stop()
        if self.image_thread:
            self.image_thread.join(timeout=15)

    @staticmethod
    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error('MQTT connection rejected: %s', reason_code)
        else:
            client.subscribe(f'smart-parking/{config.GATE_DEVICE_ID}/events/+', qos=1)
            if config.CAMERA_ENABLED and config.CAMERA_TOKEN:
                client.subscribe(f'smart-parking/{config.CAMERA_ID}/events/image-chunk', qos=1)
                client.subscribe(f'smart-parking/{config.CAMERA_ID}/events/preview-url', qos=1)
                client.subscribe(f'smart-parking/{config.CAMERA_ID}/events/preview-frame', qos=0)

    def on_message(self, client, userdata, message):
        while not self.stop_requested.is_set():
            try:
                self.save_event(message)
            except (KeyError, ValueError, TypeError, AttributeError):
                log.warning('Invalid MQTT event on %s', message.topic)
            except Exception:
                log.exception('MQTT event could not be saved')
                self.stop_requested.wait(2)
                continue
            if message.qos:
                client.ack(message.mid, message.qos)
            return

    @staticmethod
    def save_event(message):
        root, device, channel, event = message.topic.split('/')
        if message.retain or root != 'smart-parking' or channel != 'events':
            raise ValueError('Unexpected MQTT envelope')
        if device == config.CAMERA_ID and event == 'image-chunk' and config.CAMERA_ENABLED:
            camera_upload.save_chunk(message.payload)
            return
        if device == config.CAMERA_ID and event == 'preview-url' and config.CAMERA_ENABLED:
            url = json.loads(message.payload).get('url', '')
            if isinstance(url, str) and url.startswith(('http://', 'https://')) and len(url) <= 128:
                camera_upload.preview_url = url.rstrip('/')
            return
        if device == config.CAMERA_ID and event == 'preview-frame' and config.CAMERA_ENABLED:
            if 0 < len(message.payload) <= 65536:
                camera_upload.latest_preview_jpeg = bytes(message.payload)
                camera_upload.latest_preview_at = time()
            return
        if device != config.GATE_DEVICE_ID or len(message.payload) > 4096:
            raise ValueError('Unexpected MQTT envelope')
        data = json.loads(message.payload)
        event_id = data['event_id']
        if not isinstance(event_id, str) or not 1 <= len(event_id) <= 100:
            raise ValueError('Invalid event ID')
        if event == 'card-scan':
            if not isinstance(data['uid'], str) or len(data['uid']) > 20 or type(data['occurred_at']) is not int:
                raise ValueError('Invalid card scan')
            age = time() - data['occurred_at']
            if age > 20 or age < -5:
                return
        if event in ('vehicle-passed', 'gate-timeout') and (
            type(data['session_id']) is not int or data['direction'] not in ('entry', 'exit')
            or not isinstance(data['command_id'], str)
            or ('sensor_channel' in data and (type(data['sensor_channel']) is not int
                                              or not 1 <= data['sensor_channel'] <= 4))
        ):
            raise ValueError('Invalid passage event')
        if event == 'gate-control-result' and (
            not isinstance(data.get('command_id'), str) or len(data['command_id']) != 36
            or data.get('result') not in ('opened', 'closed', 'already_closed', 'auto_closed',
                                          'blocked_obstruction', 'sensor_unavailable', 'rejected_busy')
        ):
            raise ValueError('Invalid gate control result')
        if event == 'slot-changed':
            if (type(data['occupied']) is not bool or type(data['sensor_channel']) is not int
                    or not 1 <= data['sensor_channel'] <= 4):
                raise ValueError('Invalid slot reading')
            occurred_at_ms = data.get('occurred_at_ms')
            if 'occurred_at_ms' in data and (type(occurred_at_ms) is not int
                    or not 1_700_000_000_000 <= occurred_at_ms <= (time() + 5) * 1000):
                raise ValueError('Invalid slot reading timestamp')
        with transaction(workflow=True) as conn:
            fresh = conn.execute('INSERT INTO mqtt_events (device_id,event_id) VALUES (%s,%s) ON CONFLICT DO NOTHING',
                                 (device, event_id)).rowcount
            if not fresh:
                return
            if event == 'card-scan':
                workflow.card_scan(conn, device, data['uid'], occurred_at=data['occurred_at'])
            elif event in ('vehicle-passed', 'gate-timeout'):
                workflow.gate_result(conn, device, event, data)
            elif event == 'gate-control-result':
                workflow.gate_control_result(conn, device, data)
            elif event == 'slot-changed':
                conn.execute('''UPDATE parking_slots AS slot SET occupied=%s, updated_at=reading.observed_at
                    FROM (SELECT COALESCE(to_timestamp(%s::double precision / 1000), now()) AS observed_at) AS reading
                    WHERE slot.sensor_channel=%s AND (slot.updated_at IS NULL OR slot.updated_at < reading.observed_at)''',
                    (data['occupied'], occurred_at_ms, data['sensor_channel']))

    def send_commands(self):
        last_expiry_check = 0
        last_preview_ping = 0
        while not self.stop_requested.wait(0.25):
            if time() - last_expiry_check >= 5:
                try:
                    with transaction(workflow=True) as conn:
                        workflow.expire_payments(conn)
                    last_expiry_check = time()
                except Exception:
                    log.exception('Payment expiry check failed')
                    self.stop_requested.wait(2)
            if not self.client.is_connected():
                continue
            if (config.CAMERA_ENABLED and time() < camera_upload.preview_requested_until
                    and time() - last_preview_ping >= 3):
                self.client.publish(f'smart-parking/{config.CAMERA_ID}/commands/preview', '{}', qos=0, retain=False)
                last_preview_ping = time()
            try:
                with transaction() as conn:
                    item = conn.execute('''SELECT id, topic, payload FROM mqtt_outbox
                        WHERE published_at IS NULL AND expires_at > now()
                        ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED''').fetchone()
                    if item:
                        receipt = self.client.publish(item['topic'], json.dumps(item['payload']), qos=1, retain=False)
                        receipt.wait_for_publish(timeout=4)
                        if receipt.is_published():
                            conn.execute('UPDATE mqtt_outbox SET published_at=now() WHERE id=%s', (item['id'],))
                            conn.execute("""UPDATE gate_control_commands SET status='published', updated_at=now()
                                WHERE id=%s AND status='queued'""", (item['id'],))
            except Exception:
                log.exception('MQTT command delivery will retry before expiry')
                self.stop_requested.wait(1)
