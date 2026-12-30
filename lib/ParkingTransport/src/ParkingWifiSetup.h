#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>
#include <DNSServer.h>
#include <Preferences.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_system.h>

// Polled from the main loop so provisioning never waits for a connection.
class ParkingWifiSetup {
public:
  void begin(const char* device) {
    apName = String("Parking-") + device;
    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    Preferences prefs;
    if (prefs.begin("parking-wifi", true)) {
      StaticJsonDocument<512> saved;
      if (!deserializeJson(saved, prefs.getString("network", ""))) {
        ssid = saved["ssid"] | "";
        password = saved["password"] | "";
      }
      prefs.end();
    }
    disconnectedAt = millis();
    if (ssid.isEmpty()) open();
    else WiFi.begin(ssid.c_str(), password.c_str());
  }

  void open() {
    if (active) {
      Serial.printf("[WiFi setup] AP=%s password=%s URL=http://192.168.4.1\n",
                    apName.c_str(), apPassword.c_str());
      return;
    }
    char generated[9];
    snprintf(generated, sizeof(generated), "%08lX", static_cast<unsigned long>(esp_random()));
    apPassword = generated;
    token = String(esp_random(), HEX) + String(esp_random(), HEX);
    WiFi.mode(WIFI_AP_STA);
    if (!WiFi.softAP(apName.c_str(), apPassword.c_str())) {
      Serial.println("[WiFi setup] Could not start access point");
      return;
    }
    active = true;
    dns.start(53, "*", WiFi.softAPIP());
    if (!routesReady) {
      server.on("/", HTTP_GET, [this]() { page(); });
      server.on("/save", HTTP_POST, [this]() { save(); });
      server.on("/networks", HTTP_GET, [this]() { networks(); });
      server.on("/rescan", HTTP_POST, [this]() { rescan(); });
      server.onNotFound([this]() { page(); });
      routesReady = true;
    }
    server.begin();
    startNetworkScan();
    Serial.printf("[WiFi setup] AP=%s password=%s URL=http://192.168.4.1\n",
                  apName.c_str(), apPassword.c_str());
  }

  void poll(bool allowSetup) {
    if (active) {
      dns.processNextRequest();
      if (scanRunning) {
        const int result = WiFi.scanComplete();
        if (result != WIFI_SCAN_RUNNING) {
          scanRunning = false;
          scanCount = result;
        }
      }
      server.handleClient();
    }
    if (connectPending && millis() - submittedAt >= 500) {
      connectPending = false;
      testing = true;
      disconnectedAt = millis();
      WiFi.disconnect();
      WiFi.begin(candidateSsid.c_str(), candidatePassword.c_str());
    }
    if (WiFi.status() == WL_CONNECTED && !connectPending) {
      disconnectedAt = millis();
      if (testing) {
        Preferences prefs;
        if (prefs.begin("parking-wifi", false)) {
          StaticJsonDocument<512> saved;
          saved["ssid"] = candidateSsid;
          saved["password"] = candidatePassword;
          String encoded;
          serializeJson(saved, encoded);
          const bool ssidSaved = prefs.putString("network", encoded) > 0;
          prefs.end();
          if (!ssidSaved) {
            status = "Khong luu duoc cau hinh. Hay thu lai.";
            saveFailed = true;
            testing = false;
            return;
          }
        } else {
          status = "Khong mo duoc bo nho cau hinh. Hay thu lai.";
          saveFailed = true;
          testing = false;
          return;
        }
        ssid = candidateSsid;
        password = candidatePassword;
        candidatePassword = "";
        testing = false;
        Serial.println("[WiFi setup] Connected; configuration saved");
        close();
      }
    } else if (testing && millis() - disconnectedAt >= 30000) {
      testing = false;
      candidatePassword = "";
      status = "Ket noi that bai. Kiem tra ten Wi-Fi 2.4 GHz va mat khau.";
      saveFailed = true;
    } else if (!active && allowSetup && millis() - disconnectedAt >= 30000) {
      open();
    }
  }

  bool isActive() const { return active; }
  String name() const { return apName; }
  String key() const { return apPassword; }

private:
  WebServer server{80};
  DNSServer dns;
  String ssid, password, candidateSsid, candidatePassword;
  String apName, apPassword, token, status;
  bool active = false, routesReady = false, testing = false, connectPending = false;
  bool saveFailed = false;
  bool scanRunning = false;
  int scanCount = -1;
  unsigned long disconnectedAt = 0, submittedAt = 0;

  void close() {
    if (!active) return;
    server.stop();
    dns.stop();
    WiFi.softAPdisconnect(true);
    WiFi.mode(WIFI_STA);
    active = false;
    status = "";
    saveFailed = false;
  }

  bool fromAccessPoint() {
    return active && server.client().localIP() == WiFi.softAPIP();
  }

  void startNetworkScan() {
    if (scanRunning) return;
    WiFi.scanDelete();
    scanCount = WiFi.scanNetworks(true, false);
    scanRunning = scanCount == WIFI_SCAN_RUNNING;
  }

  void networks() {
    if (!fromAccessPoint()) { server.send(403, "application/json", "{\"error\":\"forbidden\"}"); return; }
    DynamicJsonDocument result(4096);
    result["scanning"] = scanRunning;
    JsonArray list = result.createNestedArray("networks");
    if (!scanRunning && scanCount >= 0) {
      const int count = min(scanCount, 30);
      for (int i = 0; i < count; ++i) {
        const String networkName = WiFi.SSID(i);
        if (networkName.isEmpty()) continue;
        JsonObject network = list.createNestedObject();
        network["ssid"] = networkName;
        network["rssi"] = WiFi.RSSI(i);
        network["secure"] = WiFi.encryptionType(i) != WIFI_AUTH_OPEN;
      }
    }
    String json;
    serializeJson(result, json);
    server.sendHeader("Cache-Control", "no-store");
    server.send(200, "application/json; charset=utf-8", json);
  }

  void rescan() {
    if (!fromAccessPoint()) { server.send(403, "application/json", "{\"error\":\"forbidden\"}"); return; }
    startNetworkScan();
    server.send(202, "application/json", "{\"scanning\":true}");
  }

  void page() {
    if (!fromAccessPoint()) { server.send(403, "text/plain", "Connect to setup Wi-Fi"); return; }
    server.sendHeader("Cache-Control", "no-store");
    String html = F("<!doctype html><html lang='vi'><head><meta charset='utf-8'>"
      "<meta name='viewport' content='width=device-width,initial-scale=1'>"
      "<meta name='theme-color' content='#f3f7f3'><title>Thiết lập Wi-Fi · Smart Parking</title>"
      "<style>*{box-sizing:border-box}body{margin:0;min-height:100vh;padding:28px 18px;display:grid;"
      "place-items:center;background:radial-gradient(ellipse at 12% 8%,#dceee3,transparent 42%),"
      "#f3f7f3;color:#19332a;font:15px/1.55 'Segoe UI',Arial,sans-serif}.wrap{width:min(100%,490px)}"
      ".brand{display:flex;align-items:center;gap:12px;margin:0 0 24px 4px}.mark{width:45px;height:45px;"
      "display:grid;place-items:center;border-radius:15px;background:#167354;color:white;font-size:24px;font-weight:800}"
      ".brand strong{display:block;font-size:16px;letter-spacing:-.4px}.brand small{color:#819187;font-size:10px;"
      "font-weight:700;letter-spacing:1.6px}.card{padding:clamp(24px,7vw,38px);border:1px solid #e1eae3;"
      "border-radius:24px;background:#fff;box-shadow:0 24px 65px #1c4b3012}.tag{display:inline-flex;"
      "align-items:center;gap:8px;padding:6px 10px;border-radius:20px;background:#edf7f0;color:#287451;"
      "font-size:11px;font-weight:700;letter-spacing:.8px}.dot{width:7px;height:7px;border-radius:50%;background:#38a576}"
      "h1{margin:19px 0 8px;font-size:clamp(27px,7vw,34px);line-height:1.15;letter-spacing:-1.5px}"
      ".intro{margin:0;color:#77877c;font-size:14px}.steps{display:flex;align-items:center;gap:9px;margin:23px 0 25px;"
      "color:#7d8d82;font-size:11px}.step{display:flex;align-items:center;gap:7px;white-space:nowrap}.num{"
      "width:23px;height:23px;display:grid;place-items:center;border-radius:50%;background:#e7f4eb;color:#17714f;font-weight:800}"
      ".line{height:1px;flex:1;background:#e4ebe5}label{display:block;margin:16px 0 7px;color:#52675a;font-size:12px;font-weight:700}"
      "input,select{width:100%;height:49px;padding:0 14px;border:1px solid #dce6de;border-radius:11px;"
      "background:#fbfdfb;color:#19332a;font:inherit;font-size:15px;outline:none}input:focus{border-color:#55a77c;"
      "box-shadow:0 0 0 3px #55a77c20}select:focus{border-color:#55a77c;box-shadow:0 0 0 3px #55a77c20}"
      ".scan-row{display:flex;gap:8px}.scan-row button{width:auto;flex:0 0 auto;height:45px;margin:0;padding:0 13px;"
      "border:1px solid #dce6de;background:#fff;color:#287451;box-shadow:none}.scan-state{min-height:18px;margin:5px 0 0;"
      "color:#839187;font-size:11px}button{width:100%;height:51px;margin-top:23px;border:0;border-radius:12px;"
      "background:#167354;color:#fff;font:inherit;font-weight:700;font-size:14px;cursor:pointer;box-shadow:0 7px 16px #16735430}"
      "button:active{transform:translateY(1px)}.status{margin:17px 0 0;padding:11px 13px;border:1px solid #f0e4c9;"
      "border-radius:10px;background:#fff9ed;color:#765f32;font-size:13px}.hint{display:flex;gap:10px;margin:19px 0 0;"
      "padding:13px;border-radius:11px;background:#f4f8f4;color:#6d7e72;font-size:12px}.hint b{color:#347252}.foot{"
      "margin:17px 0 0;text-align:center;color:#97a39a;font-size:11px}@media(max-width:380px){.steps{gap:5px;font-size:10px}.card{padding:23px}}"
      "</style></head><body><main class='wrap'><header class='brand'><span class='mark'>P</span><div>"
      "<strong>Smart Parking</strong><small>DEVICE SETUP</small></div></header><section class='card'>"
      "<span class='tag'><i class='dot'></i> THIẾT LẬP THIẾT BỊ</span><h1>Kết nối Wi-Fi</h1>"
      "<p class='intro'>Chọn mạng 2.4 GHz để đưa thiết bị vào cùng hệ thống quản lý bãi xe.</p>"
      "<div class='steps'><span class='step'><i class='num'>1</i> Chọn mạng</span><i class='line'></i>"
      "<span class='step'><i class='num'>2</i> Kết nối</span><i class='line'></i><span class='step'>"
      "<i class='num'>3</i> Hoàn tất</span></div>");
    if (status.length()) html += "<p class='status' role='status'>" + status + "</p>";
    html += F("<form method='post' action='/save'><label for='networks'>Mạng Wi-Fi đang bắt được</label>"
      "<div class='scan-row'><select id='networks' aria-label='Chọn mạng Wi-Fi đang bắt được'>"
      "<option value=''>Đang dò mạng Wi-Fi…</option></select><button type='button' onclick='rescan()'>Quét lại</button></div>"
      "<p id='scan-state' class='scan-state' role='status'></p><label for='ssid'>Tên mạng Wi-Fi (SSID)</label>"
      "<input id='ssid' name='ssid' maxlength='32' required autocomplete='off' placeholder='Ví dụ: Wifi_Nha'>"
      "<label for='password'>Mật khẩu Wi-Fi</label><input id='password' name='password' type='password' "
      "maxlength='64' autocomplete='new-password' placeholder='Nhập mật khẩu mạng'>"
      "<input type='hidden' name='token' value='");
    html += token;
    html += F("'><button type='submit'>Kết nối và lưu cấu hình <span aria-hidden='true'>→</span></button></form>"
      "<aside class='hint'><span aria-hidden='true'>ⓘ</span><span><b>Lưu ý:</b> Sau khi kết nối thành công, "
      "mạng thiết lập sẽ tự tắt. Nếu kết nối lỗi, bạn có thể mở lại trang này để thử lần nữa.</span></aside>"
      "</section><p class='foot'>Thiết bị Smart Parking · Kết nối an toàn trong mạng cục bộ</p></main>"
      "<script>const picker=document.getElementById('networks');const scanState=document.getElementById('scan-state');"
      "picker.addEventListener('change',()=>{if(picker.value)document.getElementById('ssid').value=picker.value});"
      "async function loadNetworks(){try{const response=await fetch('/networks',{cache:'no-store'});const data=await response.json();"
      "if(data.scanning){picker.replaceChildren(new Option('Đang dò mạng Wi-Fi…',''));scanState.textContent='Đang quét các mạng 2.4 GHz gần thiết bị.';"
      "setTimeout(loadNetworks,1200);return}picker.replaceChildren(new Option('Chọn mạng Wi-Fi',''));"
      "for(const network of data.networks){const suffix=network.secure?' · có mật khẩu':'';"
      "picker.add(new Option(network.ssid+' · '+network.rssi+' dBm'+suffix,network.ssid))}"
      "scanState.textContent=data.networks.length?('Tìm thấy '+data.networks.length+' mạng. Chọn mạng hoặc nhập SSID bên dưới.'):'Không tìm thấy mạng. Bấm Quét lại hoặc nhập SSID thủ công.';"
      "}catch(error){scanState.textContent='Không tải được danh sách mạng. Bấm Quét lại để thử.'}}"
      "async function rescan(){scanState.textContent='Đang bắt đầu quét…';await fetch('/rescan',{method:'POST'});loadNetworks()}loadNetworks();"
      "</script></body></html>");
    server.send(200, "text/html; charset=utf-8", html);
  }

  void save() {
    if (!fromAccessPoint() || server.arg("token") != token) {
      server.send(403, "text/plain", "Invalid setup request"); return;
    }
    const String nextSsid = server.arg("ssid");
    const String nextPassword = server.arg("password");
    if (nextSsid.isEmpty() || nextSsid.length() > 32 || nextPassword.length() > 64 ||
        (!nextPassword.isEmpty() && nextPassword.length() < 8)) {
      server.send(400, "text/plain", "SSID 1-32 bytes; password empty or 8-64 bytes"); return;
    }
    if (connectPending || testing) { server.send(409, "text/plain", "Connection in progress"); return; }
    candidateSsid = nextSsid;
    candidatePassword = nextPassword;
    submittedAt = millis();
    connectPending = true;
    saveFailed = false;
    status = "Dang ket noi. Hay cho toi da 30 giay.";
    page();
  }
};
