#!/bin/sh
set -eu
password_dir=$(mktemp -d)
password_file="$password_dir/passwd"
trap 'rm -f "$password_file"; rmdir "$password_dir"' EXIT
mosquitto_passwd -b -c "$password_file" "$MQTT_USERNAME" "$MQTT_PASSWORD"
chown mosquitto:mosquitto "$password_file"
chmod 600 "$password_file"
mv -f "$password_file" /tmp/parking-mqtt.passwd
rmdir "$password_dir"
trap - EXIT
exec mosquitto -c /mosquitto/config/mosquitto.conf
