#ifndef RFID_H
#define RFID_H

#include<Arduino.h>

void rfid_init();
void rfid_enable();
void rfid_disable();
bool rfid_readCard(String &uid);

#endif