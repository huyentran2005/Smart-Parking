#pragma once

#include <Arduino.h>
#include <MQTTClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <time.h>
#include "ParkingWifiSetup.h"

class ParkingTransport {
public:
  explicit ParkingTransport(int writeBufferSize = 1024) : mqtt(1024, writeBufferSize) {}

  void begin(const char* ssid, const char* wifiPassword, const char* host, int port,
             const char* username, const char* password, const char* ca,
             const char* device, MQTTClientCallbackSimple callback) {
    base = String("smart-parking/") + device;
    deviceId = device;
    user = username;
    secret = password;
    secured = ca[0] != '\0';
    if (secured) {
      secureClient.setCACert(ca);
      secureClient.setHandshakeTimeout(3);
    }
    Client& client = secured ? static_cast<Client&>(secureClient) : static_cast<Client&>(plainClient);
    mqtt.begin(host, port, client);
    mqtt.setTimeout(800);
    mqtt.onMessage(callback);
    // Wi-Fi credentials are provisioned locally and kept in NVS, not firmware.
    wifiSetup.begin(device);
    configTime(0, 0, "pool.ntp.org", "time.google.com");
  }

  void poll(bool allowReconnect = true) {
    wifiSetup.poll(allowReconnect);
    if (WiFi.status() != WL_CONNECTED) {
      if (millis() - lastDiagnostic >= 10000) {
        lastDiagnostic = millis();
        Serial.printf("[Network] Waiting for Wi-Fi (status=%d)\n", WiFi.status());
      }
      return;
    }
    if (!mqtt.connected()) {
      if (!clockReady() && millis() - lastDiagnostic >= 10000) {
        lastDiagnostic = millis();
        Serial.println("[Network] Wi-Fi connected; waiting for NTP time");
      }
      if (!allowReconnect || !clockReady() || millis() - lastAttempt < 5000) return;
      lastAttempt = millis();
      if (mqtt.connect(deviceId, user, secret)) {
        if (mqtt.subscribe(base + "/commands/+", 1)) {
          ++connectionGeneration;
          Serial.println("[Network] MQTT connected and subscribed");
        }
        else mqtt.disconnect();
      } else {
        Serial.printf("[Network] MQTT connection failed (error=%d)\n", mqtt.lastError());
      }
    } else {
      mqtt.loop();
    }
  }

  bool send(const char* event, const String& payload) {
    return mqtt.connected() && mqtt.publish(base + "/events/" + event, payload, false, 1);
  }

  bool send(const char* event, const uint8_t* payload, size_t length) {
    const String topic = base + "/events/" + event;
    return mqtt.connected() && mqtt.publish(topic.c_str(), reinterpret_cast<const char*>(payload), length, false, 1);
  }

  bool connected() { return mqtt.connected(); }
  static bool clockReady() { return time(nullptr) > 1700000000; }
  uint32_t generation() const { return connectionGeneration; }
  bool setupActive() const { return wifiSetup.isActive(); }
  String setupName() const { return wifiSetup.name(); }
  String setupPassword() const { return wifiSetup.key(); }
  void openWifiSetup() { wifiSetup.open(); }

private:
  ParkingWifiSetup wifiSetup;
  WiFiClient plainClient;
  WiFiClientSecure secureClient;
  MQTTClient mqtt;
  String base;
  const char* deviceId = nullptr;
  const char* user = nullptr;
  const char* secret = nullptr;
  bool secured = false;
  unsigned long lastAttempt = 0;
  unsigned long lastDiagnostic = 0;
  uint32_t connectionGeneration = 0;
};
