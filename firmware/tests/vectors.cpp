#include "../src/crypto_totp.h"
#include <cstdio>

int main() {
  if (!selfTest()) return 1;
  puts("All five token vectors passed");
  return 0;
}
