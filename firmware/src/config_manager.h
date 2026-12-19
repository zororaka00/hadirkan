#pragma once
#include <WebServer.h>

struct Config {
  String ssid, password, server, code, secret, ip, gateway, subnet, dns;
  bool load();
  bool save(WebServer &web);
};
void monitorReset();
