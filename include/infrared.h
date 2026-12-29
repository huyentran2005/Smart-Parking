#ifndef INFRARED_H
#define INFRARED_H

void infrared_init();
bool infrared_detect(int sensor);
int infrared_count_occupied();
int infrared_count_available();

#endif