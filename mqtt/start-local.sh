#!/bin/sh
set -eu
mosquitto_passwd -b -c /tmp/parking-mqtt.passwd "$MQTT_USERNAME" "$MQTT_PASSWORD"
chown mosquitto:mosquitto /tmp/parking-mqtt.passwd
chmod 600 /tmp/parking-mqtt.passwd
exec mosquitto -c /mosquitto/config/mosquitto.conf
