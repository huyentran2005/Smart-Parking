#include <Arduino.h>
#include "config.h"
#include "servo.h"
#include "ultrasonic.h"
#include "audio.h"
#include "infrared.h"
#include "oled.h"
#include "parking_gate.h"
#include "rfid.h"

#if PARKING_SENSOR_TEST

static bool testOledReady = false;
static bool testAudioReady = false;
static bool testServoReady = false;
static bool testServoOpen = false;
static unsigned long lastSensorReadAt = 0;
static unsigned long lastTestCardPollAt = 0;
static String testLastUid = "none";

void setup() {
  Serial.begin(115200);
  infrared_init();
  ultrasonic_init();
  testOledReady = oled_init();
  testAudioReady = audio_init();
  rfid_init();
  rfid_enable();
  Serial.println("[TEST] IR + ultrasonic + OLED + audio + servo + RFID; Wi-Fi disabled");
  Serial.printf("[TEST] OLED=%s audio=%s\n", testOledReady ? "OK" : "FAILED",
                testAudioReady ? "OK" : "FAILED");
  Serial.println("[TEST] Commands: o=open servo, c=close servo, p=play welcome.mp3, r=RFID on, f=RFID off");
  lastSensorReadAt = millis() - 1000;
}

void loop() {
  audio_update();
  if (Serial.available()) {
    const char command = Serial.read();
    if (command == 'o' || command == 'c') {
      if (!testServoReady) {
        barrier_init();
        testServoReady = true;
      }
      testServoOpen = command == 'o';
      if (testServoOpen) barrier_open();
      else barrier_close();
      Serial.printf("[TEST] Servo command: %s\n", testServoOpen ? "OPEN (90 deg)" : "CLOSE (0 deg)");
    } else if (command == 'p') {
      const bool playing = testAudioReady && audio_play("/welcome.mp3");
      Serial.println(playing ? "[TEST] Audio started" : "[TEST] Audio failed: check LittleFS and welcome.mp3");
    } else if (command == 'r') {
      rfid_enable();
    } else if (command == 'f') {
      rfid_disable();
    }
  }
  if (!audio_is_playing() && millis() - lastTestCardPollAt >= 100) {
    lastTestCardPollAt = millis();
    String uid;
    if (rfid_readCard(uid)) {
      testLastUid = uid;
      Serial.printf("[TEST] Card detected: %s\n", uid.c_str());
    }
  }
  if (millis() - lastSensorReadAt >= 1000) {
    lastSensorReadAt = millis();
    const float distance = getDistance();
    String ir;
    int occupied = 0;
    for (int slot = 1; slot <= 4; ++slot) {
      const bool detected = infrared_detect(slot);
      occupied += detected;
      ir += detected ? '1' : '0';
    }
    const String distanceText = distance > 0 ? String(distance, 1) + " cm" : "no echo";
    const String servoText = !testServoReady ? "idle" : (testServoOpen ? "open" : "closed");
    const String audioText = audio_is_playing() ? "playing" : "idle";
    Serial.printf("[TEST] IR=%s (1=occupied) free=%d/4 | distance=%s | servo=%s | audio=%s | UID=%s\n",
                  ir.c_str(), 4 - occupied, distanceText.c_str(), servoText.c_str(), audioText.c_str(), testLastUid.c_str());
    if (testOledReady) {
      oled_clear();
      oled_print_sensor_test("SENSOR TEST\nIR: " + ir + "\nFree: " + String(4 - occupied) +
                 "/4\nDist: " + distanceText + "\nServo: " + servoText + "\nAudio: " + audioText +
                 "\nUID:\n" + testLastUid);
      oled_show();
    }
  }
  delay(1);
}

#else

static bool oledReady = false;
static bool integrated = false;
static unsigned long lastCardPollAt = 0;

void setup() {
  Serial.begin(115200);
  infrared_init();
  oledReady = oled_init();
  audio_init();
  rfid_init();
  rfid_enable();
  integrated = parking_gate_begin(oledReady);
  Serial.println("[Parking] Send w over Serial to configure Wi-Fi while gate is idle");
  if (!integrated) {
    Serial.println("[Parking] Configure include/parking_secrets.h; gate stays closed");
    if (oledReady) {
      oled_clear();
      oled_print_sensor_test("SETUP REQUIRED\nConfigure MQTT\nparking_secrets.h\nGate closed");
      oled_show();
    }
  }
}

void loop() {
  audio_update();
  if (integrated) {
    if (Serial.available() && Serial.read() == 'w') parking_gate_wifi_setup();
    parking_gate_update();
    if (!audio_is_playing() && millis() - lastCardPollAt >= 100) {
      lastCardPollAt = millis();
      String uid;
      if (rfid_readCard(uid)) parking_gate_scan(uid);
    }
  }
  delay(1);
}

#endif
