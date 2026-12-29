#pragma once

// Copy to parking_secrets.h and fill in the settings for this ESP32.
// Legacy arguments: Wi-Fi now comes from the setup portal / NVS.
#define PARKING_WIFI_SSID ""
#define PARKING_WIFI_PASSWORD ""
#define PARKING_MQTT_HOST ""
#define PARKING_MQTT_PORT 8883
#define PARKING_MQTT_USER ""
#define PARKING_MQTT_PASSWORD ""
static constexpr char PARKING_MQTT_CA[] = R"PEM(-----BEGIN CERTIFICATE-----
REPLACE_WITH_TRUSTED_CA
-----END CERTIFICATE-----)PEM";
#define PARKING_DEVICE_ID "gate-01"
