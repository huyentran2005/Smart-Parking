#include <Arduino.h>
#include "config.h"
#include "infrared.h"

static const int irPins[4] = {
    IR_1, IR_2, IR_3, IR_4
};


void infrared_init(){
    for(int i = 0; i < 4; i++){
        pinMode(irPins[i], INPUT);
    }
}

bool infrared_detect(int sensor){
    if(sensor < 1 || sensor > 4){
        return false;
    }

    int pin = irPins[sensor - 1];
    return digitalRead(pin) == LOW; // co xe
}

int infrared_count_occupied(){
    int count = 0;
    for (int i = 1; i <= 4; i++){
        if(infrared_detect(i)) count++;
    }

    return count;
}

int infrared_count_available(){
    return 4 - infrared_count_occupied();
}
