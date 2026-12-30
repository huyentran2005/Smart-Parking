#pragma once

#define CAMERA_WIFI_SSID ""
#define CAMERA_WIFI_PASSWORD ""
#define CAMERA_MQTT_HOST ""
#define CAMERA_MQTT_PORT 8883
#define CAMERA_MQTT_USER ""
#define CAMERA_MQTT_PASSWORD ""
static constexpr char CAMERA_MQTT_CA[] = R"PEM(-----BEGIN CERTIFICATE-----
REPLACE_WITH_TRUSTED_CA
-----END CERTIFICATE-----)PEM";
#define CAMERA_DEVICE_ID "cam-01"
// Use the same value as CAMERA_TOKEN in the backend.
#define CAMERA_API_TOKEN ""
