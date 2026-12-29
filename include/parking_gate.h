#pragma once

#include <Arduino.h>

bool parking_gate_begin(bool oledReady);
void parking_gate_update();
void parking_gate_scan(const String& uid);
void parking_gate_wifi_setup();
