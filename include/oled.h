#ifndef OLED_H
#define OLED_H

#include<Arduino.h>


bool oled_init();
void print_text(const String &text);
void oled_print_sensor_test(const String &text);
void print_slot(int total_slot =4, int available_slot = 4);
void oled_print_card_uid(const String &uid);
bool print_QR(const String &payload);
bool print_QR_from_url(const char *url);
bool print_vietqr(const char *bankBin,
                  const char *accountNo,
                  const char *amount,
                  const char *addInfo);
void oled_clear();
void oled_show();

#endif
