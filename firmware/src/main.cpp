#include <Arduino.h>
#include <DNSServer.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <esp_random.h>
#include <esp_sntp.h>
#include <atomic>
#include "config_manager.h"
#include "crypto_totp.h"
#include "led_status.h"
#include "setup_html.h"
#include "trust.h"

static WebServer web(80);
static DNSServer dns;
static Config cfg;
static bool provisioning, cryptoOK, connected;
static std::atomic<bool> synced(false), sending(false);
static std::atomic<uint32_t> lastSync(0);
static uint32_t attempt, waitMs = 15000, syncStart, lastBeat;
static IPAddress reported;
static constexpr uint32_t SIX_HOURS = 6UL * 3600 * 1000;

static void noStore() {
  web.sendHeader("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0");
  web.sendHeader("Pragma", "no-cache");
  web.sendHeader("Expires", "0");
}

static void provision() {
  WiFi.mode(WIFI_AP);
  WiFi.softAP("SETUP-HADIRKAN", "12345678");
  dns.start(53, "*", WiFi.softAPIP());
  web.on("/", HTTP_GET, []() {
    noStore();
    web.send_P(200, "text/html", SETUP_HTML);
  });
  web.on("/save", HTTP_POST, []() {
    noStore();
    if (!cfg.save(web)) {
      web.send(400, "text/plain", "Check your Wi-Fi, network settings, HTTPS origin and device credentials.");
      return;
    }
    web.send(200, "text/plain", "Saved. Reconnecting to your Wi-Fi network.");
    delay(500);
    ESP.restart();
  });
  web.onNotFound([]() {
    web.sendHeader("Location", "http://192.168.4.1/");
    web.send(302, "text/plain", "");
  });
  web.begin();
}

static void heartbeat(void *) {
  WiFiClientSecure tls;
  tls.setCACert(ROOTS);
  HTTPClient request;
  request.setConnectTimeout(5000);
  request.setTimeout(5000);
  if (request.begin(tls, cfg.server + "/api/devices/heartbeat")) {
    String ip = WiFi.localIP().toString();
    String stamp = String((unsigned long)time(nullptr));
    String payload = cfg.code + "\n" + ip + "\n" + stamp;
    char sig[65];
    if (signHeartbeat(cfg.secret.c_str(), payload.c_str(), sig)) {
      const char *headers[] = {"X-Hadirkan-Branch"};
      request.collectHeaders(headers, 1);
      request.addHeader("Content-Type", "application/json");
      request.addHeader("X-Timestamp", stamp);
      request.addHeader("X-Signature", sig);
      int status = request.POST("{\"device_code\":\"" + cfg.code + "\",\"local_ip\":\"" + ip + "\"}");
      if (status != 200) {
        Serial.printf("Heartbeat failed (%d)\n", status);
      } else {
        // Only the server can confirm the branch. Never use the setup preview for access.
        static String confirmed;
        String branch = request.header("X-Hadirkan-Branch");
        if (branch.length() && branch != confirmed) {
          confirmed = branch;
          Serial.printf("Branch confirmed: %s\n", confirmed.c_str());
        }
      }
    }
    request.end();
  }
  sending = false;
}

static void sendTask(void *arg) {
  heartbeat(arg);
  vTaskDelete(nullptr);
}

static void beginSync() {
  syncStart = millis();
  configTime(0, 0, "pool.ntp.org", "time.google.com");
}

static void connectNetwork() {
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(false);
  if (cfg.ip.length()) {
    IPAddress ip, gw, mask, dnsIP;
    ip.fromString(cfg.ip);
    gw.fromString(cfg.gateway);
    mask.fromString(cfg.subnet);
    dnsIP.fromString(cfg.dns);
    if (!WiFi.config(ip, gw, mask, dnsIP)) {
      Serial.println("Static IP configuration failed");
      return;
    }
  }
  attempt = millis();
  WiFi.begin(cfg.ssid.c_str(), cfg.password.c_str());
}

static void setupCounter() {
  sntp_set_time_sync_notification_cb([](struct timeval *tv) {
    if (tv->tv_sec > 1700000000) {
      lastSync = millis();
      synced = true;
    }
  });
  sntp_set_sync_interval(SIX_HOURS);
  web.on("/", HTTP_GET, []() {
    noStore();
    uint8_t randomBytes[16];
    esp_fill_random(randomBytes, sizeof(randomBytes));
    char nonce[33], signature[65];
    for (int i = 0; i < 16; i++) snprintf(nonce + i * 2, 3, "%02x", randomBytes[i]);
    const uint32_t epoch = time(nullptr);
    if (!synced || !signScan(cfg.secret.c_str(), cfg.code.c_str(), epoch, nonce, signature)) {
      web.send(503, "text/html", "<p>Device syncing clock, please refresh in 5 seconds</p>");
      return;
    }
    web.sendHeader("Referrer-Policy", "no-referrer");
    web.sendHeader("Location", cfg.server + "/scan?d=" + cfg.code + "&w=" +
                   String(epoch / 30) + "&n=" + nonce + "&s=" + signature);
    web.send(302, "text/plain", "");
  });
  web.on("/health", HTTP_GET, []() {
    noStore();
    web.send(200, "application/json", "{\"device_code\":\"" + cfg.code +
        "\",\"local_ip\":\"" + WiFi.localIP().toString() + "\",\"ntp_synced\":" +
        (synced ? "true" : "false") + ",\"uptime_sec\":" + String(millis()/1000) + "}");
  });
  connectNetwork();
}

void setup() {
  Serial.begin(115200);
  pinMode(2, OUTPUT);
  pinMode(0, INPUT_PULLUP);
  WiFi.persistent(false);
  cryptoOK = selfTest();
  if (!cryptoOK) {
    Serial.println("Token self-test failed");
    return;
  }
  provisioning = !cfg.load();
  if (provisioning) provision();
  else setupCounter();
}

static Led serviceCounter() {
  uint32_t now = millis();
  if (WiFi.status() != WL_CONNECTED) {
    if (connected) {
      web.stop();
      connected = false;
      synced = false;
      waitMs = 2000;
      attempt = now;
    }
    if (now - attempt >= waitMs) {
      waitMs = min(60000UL, (unsigned long)waitMs * 2);
      connectNetwork();
    }
    return waitMs == 15000 ? Led::Connecting : Led::Error;
  }
  if (!connected) {
    connected = true;
    reported = IPAddress();
    web.begin();
    beginSync();
  }
  if (synced) {
    const uint32_t stamp = lastSync.load();
    if (millis() - stamp > SIX_HOURS + 60000UL) synced = false;
  }
  web.handleClient();
  if (!synced) {
    if (now - syncStart > 60000UL) { beginSync(); return Led::Connecting; }
    return now - syncStart > 20000UL ? Led::Error : Led::Connecting;
  }
  if (!sending && (reported != WiFi.localIP() || now - lastBeat >= 60000UL)) {
    sending = true;
    if (xTaskCreate(sendTask, "heartbeat", 12288, nullptr, 1, nullptr) == pdPASS) {
      lastBeat = now;
      reported = WiFi.localIP();
    } else sending = false;
  }
  return Led::Ready;
}

void loop() {
  monitorReset();
  if (!cryptoOK) updateLed(Led::Error);
  else if (provisioning) {
    updateLed(Led::Setup);
    dns.processNextRequest();
    web.handleClient();
  } else updateLed(serviceCounter());
  delay(1);
}
