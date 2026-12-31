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
#include <sys/time.h>

namespace {
ParkingTransport transport;
String receivedTopic;
String receivedPayload;
String pendingScan;
String passageEvent;
String passagePayload;
String manualGateCommandId;
String gateControlPayloads[4];
String commandId;
String direction;
String recentCommands[12];
unsigned int recentIndex = 0;
unsigned int gateControlRead = 0;
unsigned int gateControlCount = 0;
String bootId;
uint32_t eventCounter = 0;
uint32_t slotGeneration = 0;
bool oledAvailable = false;
bool paymentDisplayed = false;
struct SlotReading {
  bool occupied = false;
  bool reported = false;
  int64_t observedAtMs = 0;
};
SlotReading slotReadings[4];
bool entrySlotOccupiedAtOpen[4];
unsigned long entrySlotCandidateSince[4];
int entrySlotChannel = 0;
int entryOccupiedCountAtOpen = 0;
int availableShown = -1;
long sessionId = 0;
int64_t commandExpiry = 0;
unsigned long openedAt = 0;
unsigned long lastSensorAt = 0;
unsigned long lastSlotSendAt = 0;
unsigned long lastScanAt = 0;
unsigned long clearSince = 0;
unsigned long occupiedSince = 0;
bool waitingForAudio = false;
bool barrierOpen = false;
bool manualPassage = false;
bool vehicleSeen = false;
bool approachSeen = false;
bool obstructionWarned = false;
bool setupScreenShown = false;
unsigned long lastPromptAt = 0;
unsigned long paymentShownAt = 0;
long paymentSessionId = 0;
String noticeText;
unsigned long noticeUntil = 0;
bool noticeShown = false;

String nextEventId() { return bootId + '-' + String(++eventCounter); }

void snapshotEntrySlots() {
  entrySlotChannel = 0;
  entryOccupiedCountAtOpen = 0;
  for (int index = 0; index < 4; ++index) {
    entrySlotOccupiedAtOpen[index] = infrared_detect(index + 1);
    if (entrySlotOccupiedAtOpen[index]) ++entryOccupiedCountAtOpen;
    entrySlotCandidateSince[index] = 0;
  }
}

int detectNewEntrySlot() {
  if (entrySlotChannel) return entrySlotChannel;
  int currentOccupied = 0;
  bool current[4];
  for (int index = 0; index < 4; ++index) {
    current[index] = infrared_detect(index + 1);
    if (current[index]) ++currentOccupied;
  }
  if (currentOccupied <= entryOccupiedCountAtOpen) {
    for (int index = 0; index < 4; ++index) entrySlotCandidateSince[index] = 0;
    return 0;
  }
  for (int index = 0; index < 4; ++index) {
    if (entrySlotOccupiedAtOpen[index] || !current[index]) {
      entrySlotCandidateSince[index] = 0;
      continue;
    }
    if (!entrySlotCandidateSince[index]) entrySlotCandidateSince[index] = millis();
    else if (millis() - entrySlotCandidateSince[index] >= 400) {
      entrySlotChannel = index + 1;
      Serial.printf("[Gate] New vehicle detected in parking slot A%d\n", entrySlotChannel);
      return entrySlotChannel;
    }
  }
  return 0;
}

void reportGateControlResult(const String& id, const char* result) {
  if (id.isEmpty() || gateControlCount >= 4) return;
  StaticJsonDocument<220> doc;
  doc["event_id"] = nextEventId();
  doc["command_id"] = id;
  doc["result"] = result;
  const unsigned int index = (gateControlRead + gateControlCount) % 4;
  serializeJson(doc, gateControlPayloads[index]);
  ++gateControlCount;
}

void receive(String& topic, String& payload) {
  if (receivedTopic.isEmpty()) {
    receivedTopic = topic;
    receivedPayload = payload;
  }
}

void reportPassage(const char* event);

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
    const bool exitApproved = direction == "exit";
    audio_enqueue(exitApproved ? "/payment_success.mp3" : "/welcome.mp3", exitApproved);
  } else if (topic.endsWith("/manual-open")) {
    if (barrierOpen || waitingForAudio || !passagePayload.isEmpty()) {
      Serial.println("[Gate] Manual open ignored: gate is busy");
      reportGateControlResult(id, "rejected_busy");
      return;
    }
    paymentDisplayed = false;
    paymentShownAt = 0;
    manualPassage = true;
    vehicleSeen = false;
    clearSince = 0;
    occupiedSince = 0;
    obstructionWarned = false;
    openedAt = millis();
    direction = "";
    sessionId = 0;
    commandId = "";
    manualGateCommandId = id;
    barrier_open();
    barrierOpen = true;
    reportGateControlResult(id, "opened");
    Serial.println("[Gate] Opened manually; ultrasonic will close after passage");
  } else if (topic.endsWith("/manual-close")) {
    if (waitingForAudio) {
      Serial.println("[Gate] Manual close delayed: approval audio is still playing");
      reportGateControlResult(id, "rejected_busy");
      return;
    }
    if (!barrierOpen) {
      Serial.println("[Gate] Manual close ignored: gate is already closed");
      reportGateControlResult(id, "already_closed");
      return;
    }
    const float distance = getDistance();
    if (distance <= 0) {
      Serial.printf("[Gate] Manual close blocked; sensor distance=%.1f cm\n", distance);
      reportGateControlResult(id, "sensor_unavailable");
      audio_enqueue("/warning.mp3", true);
      return;
    }
    if (distance < CAR_DISTANCE) {
      Serial.printf("[Gate] Manual close blocked; sensor distance=%.1f cm\n", distance);
      reportGateControlResult(id, "blocked_obstruction");
      audio_enqueue("/warning.mp3", true);
      return;
    }
    barrier_close();
    barrierOpen = false;
    if (!manualPassage) {
      reportPassage(vehicleSeen ? "vehicle-passed" : "gate-timeout");
    }
    reportGateControlResult(id, "closed");
    manualPassage = false;
    manualGateCommandId = "";
    clearSince = 0;
    occupiedSince = 0;
    Serial.println("[Gate] Closed manually; lane reported clear");
  } else if (topic.endsWith("/notice")) {
    const char* text = doc["text"] | "";
    Serial.printf("[Parking] %s\n", text);
    const char* sound = doc["audio"] | "";
    if (sound[0]) audio_enqueue(sound, String(sound) == "/warning.mp3");
    if (oledAvailable && text[0] && !paymentDisplayed) {
      noticeText = String("THONG BAO\n\n") + text;
      noticeUntil = millis() + 2500;
      noticeShown = false;
    }
  }
}

void reportPassage(const char* event) {
  StaticJsonDocument<300> doc;
  doc["event_id"] = nextEventId();
  doc["session_id"] = sessionId;
  doc["direction"] = direction;
  doc["command_id"] = commandId;
  if (direction == "entry" && entrySlotChannel >= 1 && entrySlotChannel <= 4) {
    doc["sensor_channel"] = entrySlotChannel;
  }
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
      if (direction == "entry") snapshotEntrySlots();
    }
  }
  if (!barrierOpen || millis() - lastSensorAt < 100) return;
  lastSensorAt = millis();
  const float distance = getDistance();
  if (!manualPassage && direction == "entry") detectNewEntrySlot();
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
  if (!manualPassage && direction == "entry") {
    if (!entrySlotChannel) {
      if (millis() - openedAt < 60000) return;
      barrier_close();
      barrierOpen = false;
      reportPassage("gate-timeout");
      audio_enqueue("/warning.mp3", true);
      Serial.println("[Gate] Entry timed out before a parking slot was occupied");
      return;
    }
    if (millis() - clearSince < 700) return;
    barrier_close();
    barrierOpen = false;
    reportPassage("vehicle-passed");
    audio_enqueue("/park_success.mp3");
    entrySlotChannel = 0;
    manualGateCommandId = "";
    Serial.println("[Gate] Entry slot occupied and lane clear; gate closed");
    return;
  }
  if (millis() - clearSince < 700 || (!vehicleSeen && millis() - openedAt < 15000)) return;
  barrier_close();
  barrierOpen = false;
  if (!manualPassage) {
    reportPassage(vehicleSeen ? "vehicle-passed" : "gate-timeout");
    if (!vehicleSeen) {
      audio_enqueue("/warning.mp3");
    } else if (direction == "entry") {
      audio_enqueue("/park_success.mp3");
    }
  } else {
    reportGateControlResult(manualGateCommandId, "auto_closed");
  }
  manualPassage = false;
  manualGateCommandId = "";
}

void updateApproach() {
  if (barrierOpen || waitingForAudio || paymentDisplayed || !pendingScan.isEmpty() ||
      audio_is_playing() || millis() - lastSensorAt < 200) return;
  lastSensorAt = millis();
  const float distance = getDistance();
  if (distance <= 0) return;
  const bool present = distance < CAR_DISTANCE;
  if (present && !approachSeen && (!lastPromptAt || millis() - lastPromptAt >= 15000)) {
    if (infrared_count_available() == 0) {
      audio_enqueue("/full.mp3");
      if (oledAvailable) {
        noticeText = "THONG BAO\n\nBai do xe da day!";
        noticeUntil = millis() + 2500;
        noticeShown = false;
      }
    } else {
      audio_enqueue("/scan_card.mp3");
    }
    lastPromptAt = millis();
  }
  approachSeen = present;
}

bool publishSlots() {
  if (!ParkingTransport::clockReady()) return false;
  const bool newConnection = slotGeneration != transport.generation();
  if (millis() - lastSlotSendAt < 500 && !newConnection) return false;
  if (newConnection) {
    slotGeneration = transport.generation();
    for (auto& reading : slotReadings) reading = SlotReading{};
  }
  lastSlotSendAt = millis();
  timeval now{};
  gettimeofday(&now, nullptr);
  const int64_t observedAtMs = static_cast<int64_t>(now.tv_sec) * 1000 + now.tv_usec / 1000;
  for (int index = 0; index < 4; ++index) {
    auto& reading = slotReadings[index];
    const bool occupied = infrared_detect(index + 1);
    if (!reading.observedAtMs || occupied != reading.occupied) {
      reading.occupied = occupied;
      reading.reported = false;
      reading.observedAtMs = observedAtMs;
    }
  }
  for (int index = 0; index < 4; ++index) {
    auto& reading = slotReadings[index];
    if (reading.reported) continue;
    StaticJsonDocument<192> doc;
    doc["event_id"] = nextEventId();
    doc["sensor_channel"] = index + 1;
    doc["occupied"] = reading.occupied;
    doc["occurred_at_ms"] = reading.observedAtMs;
    String payload;
    serializeJson(doc, payload);
    if (!transport.send("slot-changed", payload)) return false;
    reading.reported = true;
  }
  return true;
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
    const bool slotsChecked = publishSlots();
    if (!passagePayload.isEmpty() && transport.send(passageEvent.c_str(), passagePayload)) passagePayload = "";
    if (!pendingScan.isEmpty()) {
      // Send any changed slot readings before the backend evaluates the card scan.
      if (millis() - lastScanAt > 5000 || (slotsChecked && transport.send("card-scan", pendingScan))) pendingScan = "";
    }
    if (gateControlCount) {
      if (transport.send("gate-control-result", gateControlPayloads[gateControlRead])) {
        gateControlPayloads[gateControlRead] = "";
        gateControlRead = (gateControlRead + 1) % 4;
        --gateControlCount;
      }
    }
  }
  if (oledAvailable && !paymentDisplayed) {
    if (noticeUntil && millis() < noticeUntil) {
      if (!noticeShown) {
        oled_clear();
        oled_print_sensor_test(noticeText);
        oled_show();
        noticeShown = true;
      }
    } else {
      if (noticeShown) {
        noticeShown = false;
        noticeUntil = 0;
        availableShown = -1;
      }
      if (!barrierOpen && !waitingForAudio) {
        const int available = infrared_count_available();
        if (available != availableShown) {
          availableShown = available;
          oled_clear();
          print_slot(4, available);
          oled_show();
        }
      }
    }
  }
}
