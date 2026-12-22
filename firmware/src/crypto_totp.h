#pragma once
#include <stdint.h>

bool totp(const char *secret, uint64_t epoch, char token[7]);
bool selfTest();
bool signHeartbeat(const char *secret, const char *payload, char signature[65]);
bool signScan(const char *secret, const char *code, uint32_t epoch, const char *nonce, char signature[65]);
