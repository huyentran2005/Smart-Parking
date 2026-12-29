#include "config.h"
#include "servo.h"
#include <ESP32Servo.h>

Servo barrier;

void barrier_init(){
    barrier.attach(SERVO_PIN, 500, 2400);
}

void barrier_open(){
    barrier.write(90);
}

void barrier_close(){
    barrier.write(0);
}