#include <Arduino.h>
#include <ArduinoJson.h>
#include <ParkingTransport.h>
#include <esp_camera.h>
#include <WebServer.h>
#include <esp_system.h>
#include <mbedtls/md.h>

#if __has_include("camera_secrets.h")
#include "camera_secrets.h"
#else
#include "camera_secrets.example.h"
#endif

static constexpr size_t imageChunkSize = 8192;
static constexpr size_t imageHeaderSize = 52;
static constexpr size_t signatureSize = 32;
static constexpr size_t maximumImageSize = 2000000;
static uint8_t imagePacket[imageHeaderSize + imageChunkSize + signatureSize];
static ParkingTransport transport(sizeof(imagePacket) + 192);
static camera_fb_t* uploadImage = nullptr;
static size_t uploadedBytes = 0;
static String captureId;
static String lastCaptureId;
static int64_t captureExpiry = 0;
static unsigned long lastAttempt = 0;
static bool cameraReady = false;
static bool transportReady = false;
static WebServer preview{8081};
static String previewPassword;
static String announcedAddress;

static camera_fb_t* freshFrame() {
  camera_fb_t* stale = esp_camera_fb_get();
  if (stale) esp_camera_fb_return(stale);
  return esp_camera_fb_get();
}

static bool authorizePreview() {
  if (preview.authenticate("camera", previewPassword.c_str())) return true;
  preview.requestAuthentication();
  return false;
}

static void initializePreview() {
  char key[9];
  snprintf(key, sizeof(key), "%08lX", static_cast<unsigned long>(esp_random()));
  previewPassword = key;
  preview.on("/", HTTP_GET, []() {
    if (!authorizePreview()) return;
    preview.sendHeader("Cache-Control", "no-store");
    preview.send(200, "text/html; charset=utf-8", R"HTML(<!doctype html>
<html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Smart Parking Camera</title><style>body{font:18px sans-serif;max-width:960px;margin:24px auto;padding:16px;background:#14232a;color:#fff}img{width:100%;background:#000}button{padding:12px;margin:12px 8px 12px 0}#status{min-height:24px}</style>
<h1>Smart Parking Camera</h1><p>Xem anh de canh goc chup bien so.</p>
<button onclick="running=true;refresh()">Xem lien tuc</button><button onclick="running=false">Dung</button>
<button onclick="refresh()">Chup mot anh</button><p id="status">San sang</p><img id="frame" alt="Anh camera">
<script>let running=false,busy=false;const img=document.getElementById('frame'),status=document.getElementById('status');
async function refresh(){if(busy)return;busy=true;try{const r=await fetch('/snapshot?t='+Date.now(),{cache:'no-store'});if(!r.ok)throw Error(await r.text());const url=URL.createObjectURL(await r.blob());const old=img.src;img.src=url;if(old.startsWith('blob:'))URL.revokeObjectURL(old);status.textContent='Da nhan anh '+new Date().toLocaleTimeString();}catch(e){status.textContent=e.message;}finally{busy=false;if(running)setTimeout(refresh,1000);}}refresh();</script></html>)HTML");
  });
  preview.on("/snapshot", HTTP_GET, []() {
    if (!authorizePreview()) return;
    if (!cameraReady) { preview.send(503, "text/plain", "Camera initialization failed; check Serial"); return; }
    if (!captureId.isEmpty()) { preview.send(503, "text/plain", "Camera busy capturing for parking session"); return; }
    camera_fb_t* frame = freshFrame();
    if (!frame) { preview.send(503, "text/plain", "Could not capture image"); return; }
    preview.sendHeader("Cache-Control", "no-store");
    preview.setContentLength(frame->len);
    preview.send(200, "image/jpeg", "");
    WiFiClient client = preview.client();
    client.setTimeout(1000);
    const size_t sent = client.write(frame->buf, frame->len);
    if (sent != frame->len) client.stop();
    esp_camera_fb_return(frame);
  });
  preview.begin();
  Serial.printf("[Preview] Port=8081 user=camera password=%s\n", previewPassword.c_str());
}

static bool initializeCamera() {
  // AI Thinker ESP32-CAM board with OV2640.
  camera_config_t config{};
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = 5;
  config.pin_d1 = 18;
  config.pin_d2 = 19;
  config.pin_d3 = 21;
  config.pin_d4 = 36;
  config.pin_d5 = 39;
  config.pin_d6 = 34;
  config.pin_d7 = 35;
  config.pin_xclk = 0;
  config.pin_pclk = 22;
  config.pin_vsync = 25;
  config.pin_href = 23;
  config.pin_sccb_sda = 26;
  config.pin_sccb_scl = 27;
  config.pin_pwdn = 32;
  config.pin_reset = -1;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = psramFound() ? FRAMESIZE_SXGA : FRAMESIZE_CIF;
  config.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  config.jpeg_quality = 8;
  config.fb_count = 1;
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  const esp_err_t result = esp_camera_init(&config);
  Serial.printf("[Camera] Initialization=0x%X PSRAM=%s\n", result, psramFound() ? "yes" : "no");
  return result == ESP_OK;
}

static void receive(String& topic, String& payload) {
  if (!topic.endsWith("/capture") || !captureId.isEmpty()) return;
  StaticJsonDocument<384> doc;
  if (deserializeJson(doc, payload)) return;
  const String id = doc["capture_id"] | "";
  const int64_t expiry = doc["expires_at"].as<int64_t>();
  if (id.length() != 36 || id == lastCaptureId || !ParkingTransport::clockReady() || expiry <= time(nullptr)) return;
  for (unsigned int index = 0; index < id.length(); ++index) {
    if (!isxdigit(id[index]) && id[index] != '-') return;
  }
  captureId = id;
  captureExpiry = time(nullptr) + 120;
}

static void finishUpload() {
  if (uploadImage) {
    esp_camera_fb_return(uploadImage);
    uploadImage = nullptr;
  }
  uploadedBytes = 0;
  captureId = "";
}

static void writeUint32(uint8_t* field, uint32_t value) {
  for (int index = 3; index >= 0; --index) {
    field[index] = value & 0xff;
    value >>= 8;
  }
}

static void uploadChunk() {
  if (!uploadImage) {
    uploadImage = freshFrame();
    if (!uploadImage) {
      lastAttempt = millis();
      return;
    }
    if (!uploadImage->len || uploadImage->len > maximumImageSize) {
      Serial.println("[Camera] JPEG size is outside the supported range");
      lastCaptureId = captureId;
      finishUpload();
      return;
    }
    // UUID, random transfer ID, image size and chunk index precede the JPEG bytes.
    memcpy(imagePacket, captureId.c_str(), 36);
    esp_fill_random(imagePacket + 36, 8);
    writeUint32(imagePacket + 44, uploadImage->len);
  }
  const size_t length = min(imageChunkSize, uploadImage->len - uploadedBytes);
  writeUint32(imagePacket + 48, uploadedBytes / imageChunkSize);
  memcpy(imagePacket + imageHeaderSize, uploadImage->buf + uploadedBytes, length);
  const size_t signedLength = imageHeaderSize + length;
  const auto* secret = reinterpret_cast<const uint8_t*>(CAMERA_API_TOKEN);
  if (mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), secret, strlen(CAMERA_API_TOKEN),
                     imagePacket, signedLength, imagePacket + signedLength) != 0 ||
      !transport.send("image-chunk", imagePacket, signedLength + signatureSize)) {
    lastAttempt = millis();
    return;
  }
  uploadedBytes += length;
  if (uploadedBytes == uploadImage->len) {
    Serial.printf("[Camera] Published %u JPEG bytes via MQTT\n", static_cast<unsigned int>(uploadedBytes));
    lastCaptureId = captureId;
    finishUpload();
  }
}

void setup() {
  Serial.begin(115200);
  if (!CAMERA_MQTT_HOST[0] || !CAMERA_API_TOKEN[0]) {
    Serial.println("[Camera] Configure camera_secrets.h");
    return;
  }
  cameraReady = initializeCamera();
  if (!cameraReady) {
    Serial.println("[Camera] Initialization failed");
  }
  transport.begin(CAMERA_WIFI_SSID, CAMERA_WIFI_PASSWORD, CAMERA_MQTT_HOST, CAMERA_MQTT_PORT,
                  CAMERA_MQTT_USER, CAMERA_MQTT_PASSWORD, CAMERA_MQTT_CA, CAMERA_DEVICE_ID, receive);
  transportReady = true;
  initializePreview();
}

void loop() {
  if (!transportReady) { delay(10); return; }
  transport.poll();
  preview.handleClient();
  if (Serial.available() && Serial.read() == 'w') {
    if (captureId.isEmpty()) transport.openWifiSetup();
    Serial.printf("[Preview] user=camera password=%s\n", previewPassword.c_str());
  }
  const String address = WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString() : "";
  if (!address.isEmpty() && address != announcedAddress) {
    announcedAddress = address;
    Serial.printf("[Preview] Open http://%s:8081\n", address.c_str());
  }
  if (!captureId.isEmpty() && time(nullptr) >= captureExpiry) {
    finishUpload();
  } else if (cameraReady && !captureId.isEmpty() && transport.connected() && millis() - lastAttempt >= 800) {
    uploadChunk();
  }
  delay(10);
}
