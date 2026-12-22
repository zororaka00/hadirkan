#include "crypto_totp.h"
#include <stdio.h>
#include <string.h>

#ifdef ARDUINO
#include <mbedtls/md.h>
#elif defined(_WIN32)
#include <windows.h>
#include <bcrypt.h>
#pragma comment(lib, "bcrypt.lib")
#else
#include <openssl/hmac.h>
#endif

static bool mac(const char *key, const uint8_t *msg, size_t size, uint8_t hash[32]) {
#ifdef ARDUINO
  const auto *info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  return info && mbedtls_md_hmac(info, (const uint8_t *)key, strlen(key), msg, size, hash) == 0;
#elif defined(_WIN32)
  BCRYPT_ALG_HANDLE alg;
  if (BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, nullptr,
                                  BCRYPT_ALG_HANDLE_HMAC_FLAG) != 0) return false;
  auto status = BCryptHash(alg, (PUCHAR)key, (ULONG)strlen(key), (PUCHAR)msg, (ULONG)size, hash, 32);
  BCryptCloseAlgorithmProvider(alg, 0);
  return status == 0;
#else
  return HMAC(EVP_sha256(), key, strlen(key), msg, size, hash, nullptr) != nullptr;
#endif
}

bool totp(const char *secret, uint64_t epoch, char token[7]) {
  uint8_t msg[8], hash[32];
  uint64_t counter = epoch / 30;
  for (int i = 7; i >= 0; --i, counter >>= 8) msg[i] = counter & 255;
  if (!mac(secret, msg, 8, hash)) return false;
  const auto *p = hash + (hash[31] & 15);
  uint32_t n = ((p[0] & 127) << 24) | (p[1] << 16) | (p[2] << 8) | p[3];
  snprintf(token, 7, "%06u", (unsigned)(n % 1000000));
  return true;
}

bool signHeartbeat(const char *secret, const char *payload, char signature[65]) {
  uint8_t hash[32];
  if (!mac(secret, (const uint8_t *)payload, strlen(payload), hash)) return false;
  for (int i = 0; i < 32; i++) snprintf(signature + i*2, 3, "%02x", hash[i]);
  return true;
}

bool signScan(const char *secret, const char *code, uint32_t epoch, const char *nonce, char signature[65]) {
  char token[7], payload[144];
  if (!totp(secret, epoch, token)) return false;
  int size = snprintf(payload, sizeof(payload), "scan-v1\n%s\n%lu\n%s\n%s",
                      code, (unsigned long)(epoch / 30), nonce, token);
  return size > 0 && size < (int)sizeof(payload) && signHeartbeat(secret, payload, signature);
}

bool selfTest() {
  const char key[] = "12345678901234567890123456789012";
  const struct { uint64_t epoch; const char *expected; } vectors[] = {
    {59,"119246"}, {1111111109,"084774"}, {1234567890,"819424"},
    {2000000000,"698825"}, {20000000000ULL,"737706"}
  };
  char actual[7];
  for (auto v : vectors)
    if (!totp(key, v.epoch, actual) || strcmp(v.expected, actual) != 0) return false;
  char signature[65];
  return signScan(key, "TEST-01", 2000000000, "0123456789abcdef0123456789abcdef", signature) &&
         strcmp(signature, "9796dc4e0accc6a406e450161cf4d613fa4f416b3f1911250533d55fe94dd7f1") == 0 &&
         signHeartbeat(key, "TEST-01\n192.168.1.250\n2000000000", signature) &&
         strcmp(signature, "347390cf53fd61f7a7fe5f1527741226784daddd905591da6905ea28d95b5fd2") == 0;
}
