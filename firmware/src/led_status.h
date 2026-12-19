#pragma once
enum class Led { Setup, Connecting, Ready, Error };
void updateLed(Led state);
