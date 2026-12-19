#include <Arduino.h>
#include "led_status.h"

void updateLed(Led state) {
  uint32_t t = millis();
  bool on = state == Led::Connecting;
  if (state == Led::Setup) on = t % 400 < 200;
  if (state == Led::Ready) on = t % 3000 < 170;
  if (state == Led::Error) on = t % 1600 < 140 || (t % 1600 >= 280 && t % 1600 < 420);
  digitalWrite(2, on);
}
