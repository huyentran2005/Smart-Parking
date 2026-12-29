#ifndef AUDIO_H
#define AUDIO_H

bool audio_init();
bool audio_play(const char *filename);
bool audio_enqueue(const char *filename, bool urgent = false);
void audio_update();
bool audio_is_playing();

#endif
