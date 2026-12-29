#include <Arduino.h>
#include "config.h"
#include "ultrasonic.h"

void ultrasonic_init(){
    pinMode(TRIG_PIN_2, OUTPUT);
    pinMode(ECHO_PIN_2, INPUT);

    digitalWrite(TRIG_PIN_2, LOW);
}

float getDistance(){
    digitalWrite(TRIG_PIN_2, LOW);
    delayMicroseconds(2);

    digitalWrite(TRIG_PIN_2, HIGH);
    delayMicroseconds(10);
    digitalWrite(TRIG_PIN_2, LOW);

    unsigned long duration = pulseIn(ECHO_PIN_2, HIGH, 30000);

    if (duration == 0){
        return -1;
    }

    return duration * 0.0343f / 2.0f;
}

bool isCarDetected(){
    float distance = getDistance();
    return distance > 0 && distance < CAR_DISTANCE;
}
