#include "../src/crypto_totp.h"
#include <cstdio>

int main() {
  if (!selfTest()) return 1;
  puts("All token, scan and heartbeat vectors passed");
  return 0;
}
