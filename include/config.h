#ifndef CONFIG_H
#define CONFIG_H

// Set to 0 to restore the normal RFID / parking workflow.
#define PARKING_SENSOR_TEST 0


//  OLED
#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64
#define OLED_SDA 21
#define OLED_SCL 22
#define OLED_ADDRESS 0x3C
#define OLED_RESET -1

// WIFI
#define WIFI_SSID "Sony Bravia"
#define WIFI_PASSWORD "71767130"


// MB Bank (VietQR/NAPAS)
#define VIETQR_BANK_BIN "970422"
#define VIETQR_ACCOUNT_NO "0357025570"
#define VIETQR_AMOUNT "5000"
#define VIETQR_ADD_INFO "THANHTOAN"

//  MAX98357A
#define I2S_BCLK 26
#define I2S_LRC 25
#define I2S_DIN 27


// infrared
#define IR_1 32
#define IR_2 33
#define IR_3 34
#define IR_4 35


// Servo 
#define SERVO_PIN 18


// HC-SR04

// #define TRIG_PIN_1 5
// #define ECHO_PIN_1 19
#define TRIG_PIN_2 17
#define ECHO_PIN_2 16
#define CAR_DISTANCE 10

// RFID RC522
#define RFID_SS_PIN   13
#define RFID_SCK_PIN  14
#define RFID_MOSI_PIN 23
#define RFID_MISO_PIN 36
#define RFID_RST_PIN  4


#endif
