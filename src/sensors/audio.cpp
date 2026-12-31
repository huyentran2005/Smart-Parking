#include <Arduino.h>
#include <LittleFS.h>

#include <AudioFileSourceLittleFS.h>
#include <AudioGeneratorMP3.h>
#include <AudioOutputI2S.h>

#include "audio.h"
#include "config.h"

static AudioGeneratorMP3* mp3 = nullptr;
static AudioFileSourceLittleFS* file = nullptr;
static AudioOutputI2S* output = nullptr;
static String pendingAudio[6];
static unsigned int pendingCount = 0;
static String lastQueued;
static unsigned long lastQueuedAt = 0;

// Dung bai dang phat va giai phong bo nho cua file, bo giai ma.
static void audio_stop(){
    if (mp3){
        if (mp3->isRunning()) mp3->stop();
        delete mp3;
        mp3 = nullptr;
    }

    if (file){
        delete file;
        file = nullptr;
    }
}

// Khoi tao LittleFS va ngo ra am thanh I2S.
bool audio_init(){
    if(!LittleFS.begin(false)){
        Serial.println("[Audio] LittleFS mount failed!");
        return false;
    }

    output = new AudioOutputI2S();
    output->SetPinout(
        I2S_BCLK,
        I2S_LRC,
        I2S_DIN
    );

    output->SetGain(0.25f);

    return true;
}

// Mo file MP3 trong LittleFS va bat dau phat.
bool audio_play(const char* filename){
    if(!output) return false;

    audio_stop();
    if(!LittleFS.exists(filename)){
        Serial.printf("[AUDIO] File not found: %s\n", filename);
        return false;
    }

    file = new AudioFileSourceLittleFS(filename);
    mp3 = new AudioGeneratorMP3();

    if(!mp3->begin(file, output)){
        audio_stop();
        return false;
    }

    Serial.printf("[AUDIO] Playing: %s\n", filename);
    return true;
}

bool audio_enqueue(const char* filename, bool urgent){
    if (filename && strcmp(filename, "/warning.mp3") == 0) return false;
    if (!output || !filename || !LittleFS.exists(filename)) return false;
    if (lastQueued == filename && millis() - lastQueuedAt < 2000) return true;
    if (urgent) {
        pendingCount = 0;
        audio_stop();
    }
    if (pendingCount >= 6) return false;
    pendingAudio[pendingCount++] = filename;
    lastQueued = filename;
    lastQueuedAt = millis();
    return true;
}

// Cap nhat bo giai ma lien tuc; dung khi bai hat ket thuc hoac bi loi.
void audio_update(){
    if(mp3 && mp3->isRunning()){
        if(!mp3->loop()){
            audio_stop();
        }
    }
    if ((!mp3 || !mp3->isRunning()) && pendingCount) {
        const String next = pendingAudio[0];
        for (unsigned int i = 1; i < pendingCount; ++i) pendingAudio[i - 1] = pendingAudio[i];
        --pendingCount;
        audio_play(next.c_str());
    }
}

// Tra ve true neu MP3 van dang phat.
bool audio_is_playing(){
    return pendingCount || (mp3 && mp3->isRunning());
}
