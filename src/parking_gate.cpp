#include "parking_gate.h"

#if __has_include("parking_secrets.h")
#include "parking_secrets.h"
#else
#include "parking_secrets.example.h"
#endif
#include "audio.h"
#include "config.h"
#include "infrared.h"
#include "oled.h"
#include "servo.h"
#include "ultrasonic.h"
#include <ArduinoJson.h>
#include <ParkingTransport.h>
#include <esp_system.h>

namespace {
ParkingTransport transport;
String receivedTopic;
String receivedPayload;
String pendingScan;
String passageEvent;
String passagePayload;
String commandId;
String direction;
String recentCommands[12];
unsigned int recentIndex = 0;
String bootId;
uint32_t eventCounter = 0;
uint32_t slotGeneration = 0;
bool oledAvailable = false;
bool paymentDisplayed = false;
bool slotsDirty = true;
bool slotReports[4] = {};
int availableShown = -1;
long sessionId = 0;
int64_t commandExpiry = 0;
unsigned long openedAt = 0;
unsigned long lastSensorAt = 0;
unsigned long lastSlotSendAt = 0;
unsigned long lastSnapshotAt = 0;
unsigned long lastScanAt = 0;
unsigned long clearSince = 0;
unsigned long occupiedSince = 0;
bool waitingForAudio = false;
bool barrierOpen = false;
bool vehicleSeen = false;
bool approachSeen = false;
bool obstructionWarned = false;
bool setupScreenShown = false;
unsigned long lastPromptAt = 0;
unsigned long paymentShownAt = 0;
long paymentSessionId = 0;

String nextEventId() { return bootId + '-' + String(++eventCounter); }

void receive(String& topic, String& payload) {
  if (receivedTopic.isEmpty()) {
    receivedTopic = topic;
    receivedPayload = payload;
  }
}

void acceptCommand() {
  if (receivedTopic.isEmpty()) return;
  const String topic = receivedTopic;
  receivedTopic = "";
  StaticJsonDocument<640> doc;
  if (deserializeJson(doc, receivedPayload)) return;
  const String id = doc["command_id"] | "";
  const int64_t expiry = doc["expires_at"].as<int64_t>();
  if (id.isEmpty() || !ParkingTransport::clockReady() || expiry <= time(nullptr)) return;
  for (const auto& previous : recentCommands) if (previous == id) return;
  recentCommands[recentIndex++ % 12] = id;

  if (topic.endsWith("/show-payment") && !barrierOpen && !waitingForAudio) {
    if (oledAvailable) {
      const String amount = String(doc["amount_vnd"].as<long>());
      paymentDisplayed = print_vietqr(doc["bank_bin"] | "", doc["account_no"] | "",
                                     amount.c_str(), doc["order_code"] | "");
      const long requestedSession = doc["session_id"].as<long>();
      if (requestedSession != paymentSessionId || !paymentShownAt) {
        paymentSessionId = requestedSession;
        paymentShownAt = millis();
        audio_enqueue(paymentDisplayed ? "/payment_qr.mp3" : "/warning.mp3", !paymentDisplayed);
      }
    }
  } else if (topic.endsWith("/payment-expired") && !barrierOpen && !waitingForAudio &&
             doc["session_id"].as<long>() == paymentSessionId && paymentShownAt) {
    paymentDisplayed = false;
    paymentShownAt = 0;
    availableShown = -1;
    audio_enqueue("/payment_failed.mp3", true);
  } else if ((topic.endsWith("/entry-approved") || topic.endsWith("/exit-approved")) &&
             !barrierOpen && !waitingForAudio && passagePayload.isEmpty()) {
    direction = topic.endsWith("/entry-approved") ? "entry" : "exit";
    sessionId = doc["session_id"].as<long>();
    commandId = id;
    commandExpiry = expiry;
    paymentDisplayed = false;
    paymentShownAt = 0;
    availableShown = -1;
    waitingForAudio = true;
    audio_enqueue(direction == "entry" ? "/welcome.mp3" : "/payment_success.mp3");
  } else if (topic.endsWith("/notice")) {
    Serial.printf("[Parking] %s\n", doc["text"] | "");
    const char* sound = doc["audio"] | "";
    if (sound[0]) audio_enqueue(sound, String(sound) == "/warning.mp3");
  }
}

void reportPassage(const char* event) {
  StaticJsonDocument<300> doc;
  doc["event_id"] = nextEventId();
  doc["session_id"] = sessionId;
  doc["direction"] = direction;
  doc["command_id"] = commandId;
  passageEvent = event;
  passagePayload = "";
  serializeJson(doc, passagePayload);
}

void updateBarrier() {
  if (waitingForAudio && !audio_is_playing()) {
    waitingForAudio = false;
    if (time(nullptr) >= commandExpiry) {
      reportPassage("gate-timeout");
    } else {
      barrier_open();
      barrierOpen = true;
      vehicleSeen = false;
      clearSince = 0;
      occupiedSince = 0;
      obstructionWarned = false;
      openedAt = millis();
    }
  }
  if (!barrierOpen || millis() - lastSensorAt < 100) return;
  lastSensorAt = millis();
  const float distance = getDistance();
  if (!obstructionWarned && millis() - openedAt >= 15000) {
    obstructionWarned = true;
    audio_enqueue("/warning.mp3", true);
  }
  if (distance <= 0) {
    clearSince = 0;
    occupiedSince = 0;
    return;
  }
  if (distance < CAR_DISTANCE) {
    if (!occupiedSince) occupiedSince = millis();
    if (millis() - occupiedSince >= 200) vehicleSeen = true;
    clearSince = 0;
    return;
  }
  occupiedSince = 0;
  if (!clearSince) clearSince = millis();
  if (millis() - clearSince < 700 || (!vehicleSeen && millis() - openedAt < 15000)) return;
  barrier_close();
  barrierOpen = false;
  reportPassage(vehicleSeen ? "vehicle-passed" : "gate-timeout");
  audio_enqueue(vehicleSeen ? (direction == "entry" ? "/park_success.mp3" : "/exit.mp3") : "/warning.mp3");
}

void updateApproach() {
  if (barrierOpen || waitingForAudio || paymentDisplayed || !pendingScan.isEmpty() ||
      audio_is_playing() || millis() - lastSensorAt < 200) return;
  lastSensorAt = millis();
  const float distance = getDistance();
  if (distance <= 0) return;
  const bool present = distance < CAR_DISTANCE;
  if (present && !approachSeen && (!lastPromptAt || millis() - lastPromptAt >= 15000)) {
    audio_enqueue("/scan_card.mp3");
    lastPromptAt = millis();
  }
  approachSeen = present;
}

void publishSlots() {
  const bool newConnection = slotGeneration != transport.generation();
  const bool snapshotDue = newConnection || slotsDirty || millis() - lastSnapshotAt >= 30000;
  if (millis() - lastSlotSendAt < 500 && !newConnection) return;
  lastSlotSendAt = millis();
  for (int index = 0; index < 4; ++index) {
    const bool occupied = infrared_detect(index + 1);
    if (!snapshotDue && occupied == slotReports[index]) continue;
    StaticJsonDocument<160> doc;
    doc["event_id"] = nextEventId();
    doc["sensor_channel"] = index + 1;
    doc["occupied"] = occupied;
    String payload;
    serializeJson(doc, payload);
    if (!transport.send("slot-changed", payload)) {
      slotsDirty = true;
      return;
    }
    slotReports[index] = occupied;
  }
  slotsDirty = false;
  if (snapshotDue) lastSnapshotAt = millis();
  slotGeneration = transport.generation();
}
}  // namespace

bool parking_gate_begin(bool oledReady) {
  barrier_init();
  barrier_close();
  if (!PARKING_MQTT_HOST[0]) return false;
  oledAvailable = oledReady;
  bootId = String(esp_random(), HEX) + String(esp_random(), HEX);
  ultrasonic_init();
  transport.begin(PARKING_WIFI_SSID, PARKING_WIFI_PASSWORD, PARKING_MQTT_HOST, PARKING_MQTT_PORT,
                  PARKING_MQTT_USER, PARKING_MQTT_PASSWORD, PARKING_MQTT_CA, PARKING_DEVICE_ID, receive);
  return true;
}

void parking_gate_scan(const String& uid) {
  if (transport.setupActive()) return;
  if (barrierOpen || waitingForAudio || !pendingScan.isEmpty() || !passagePayload.isEmpty()) return;
  if (!ParkingTransport::clockReady()) return;
  if (lastScanAt && millis() - lastScanAt < 1500) return;
  lastScanAt = millis();
  StaticJsonDocument<200> doc;
  doc["event_id"] = nextEventId();
  doc["uid"] = uid;
  doc["occurred_at"] = static_cast<int64_t>(time(nullptr));
  serializeJson(doc, pendingScan);
}

void parking_gate_wifi_setup() {
  if (barrierOpen || waitingForAudio || !passagePayload.isEmpty() || !pendingScan.isEmpty() || paymentDisplayed) {
    Serial.println("[WiFi setup] Wait until the current passage finishes");
    return;
  }
  transport.openWifiSetup();
}

void parking_gate_update() {
  updateBarrier();
  updateApproach();
  transport.poll(!audio_is_playing() && !barrierOpen);
  if (transport.setupActive() && !barrierOpen && !waitingForAudio) {
    if (oledAvailable && !setupScreenShown) {
      paymentDisplayed = false;
      oled_clear();
      oled_print_sensor_test("WIFI SETUP\n" + transport.setupName() + "\nPass: " +
                             transport.setupPassword() + "\n192.168.4.1\nWi-Fi 2.4 GHz");
      oled_show();
      setupScreenShown = true;
    }
    return;
  }
  if (setupScreenShown) {
    setupScreenShown = false;
    availableShown = -1;
  }
  acceptCommand();
  if (!audio_is_playing() && !barrierOpen) {
    publishSlots();
    if (!passagePayload.isEmpty() && transport.send(passageEvent.c_str(), passagePayload)) passagePayload = "";
    if (!pendingScan.isEmpty()) {
      if (millis() - lastScanAt > 5000 || transport.send("card-scan", pendingScan)) pendingScan = "";
    }
  }
  if (oledAvailable && !paymentDisplayed) {
    const int available = infrared_count_available();
    if (available != availableShown) {
      availableShown = available;
      oled_clear();
      print_slot(4, available);
      oled_show();
    }
  }
}
