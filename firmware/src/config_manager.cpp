#include "config_manager.h"
#include <Preferences.h>
#include <WiFi.h>
#include <ctype.h>

bool Config::load() {
  Preferences nvs;
  if (!nvs.begin("hadirkan", true)) return false;
  bool ok = nvs.getBool("ready");
  ssid = nvs.getString("ssid");
  password = nvs.getString("pass");
  server = nvs.getString("server");
  code = nvs.getString("code");
  secret = nvs.getString("secret");
  ip = nvs.getString("ip");
  gateway = nvs.getString("gateway");
  subnet = nvs.getString("subnet");
  dns = nvs.getString("dns");
  nvs.end();
  return ok && ssid.length() && secret.length() == 32 && server.startsWith("https://");
}

bool Config::save(WebServer &web) {
  ssid = web.arg("ssid");
  password = web.arg("password");
  server = web.arg("server");
  if (server.endsWith("/")) server.remove(server.length()-1);
  code = web.arg("code");
  secret = web.arg("secret");
  ip = web.arg("ip");
  gateway = web.arg("gateway");
  subnet = web.arg("subnet");
  dns = web.arg("dns");
  if (!ssid.length() || ssid.length() > 32 || password.length() < 8 || password.length() > 63 ||
      !server.startsWith("https://") || server.length() < 9 || server.length() > 200 ||
      !code.length() || code.length() > 64 || secret.length() != 32) return false;
  for (char c : server.substring(8))
    if (!isalnum((unsigned char)c) && c != '.' && c != '-' && c != ':') return false;
  for (char c : code)
    if (!isalnum((unsigned char)c) && c != '_' && c != '-') return false;
  for (char c : secret) if (!isxdigit((unsigned char)c)) return false;
  IPAddress parsed;
  if (ip.length() && (!parsed.fromString(ip) || !parsed.fromString(gateway) ||
                      !parsed.fromString(subnet) || !parsed.fromString(dns))) return false;
  Preferences nvs;
  if (!nvs.begin("hadirkan", false)) return false;
  bool ok = nvs.clear() && nvs.putString("ssid", ssid) && nvs.putString("pass", password)
    && nvs.putString("server", server) && nvs.putString("code", code) && nvs.putString("secret", secret);
  if (ip.length()) ok = ok && nvs.putString("ip", ip) && nvs.putString("gateway", gateway)
    && nvs.putString("subnet", subnet) && nvs.putString("dns", dns);
  ok = ok && nvs.putBool("ready", true);
  nvs.end();
  return ok;
}

void monitorReset() {
  static uint32_t pressed = 0;
  if (digitalRead(0)) pressed = 0;
  else if (!pressed) pressed = millis();
  else if (millis() - pressed >= 5000) {
    Preferences nvs;
    if (nvs.begin("hadirkan", false)) {
      nvs.clear();
      nvs.end();
    }
    WiFi.disconnect(true, true);
    ESP.restart();
  }
}
