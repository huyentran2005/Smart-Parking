#include <Arduino.h>
#include <ArduinoJson.h>
#include <ParkingTransport.h>
#include <esp_camera.h>
#include <esp_http_server.h>
#include <esp_system.h>
#include <mbedtls/md.h>
#include <freertos/semphr.h>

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
static httpd_handle_t previewServer = nullptr;
static SemaphoreHandle_t cameraMutex = nullptr;
static volatile bool captureActive = false;
static unsigned long previewUntil = 0;
static unsigned long lastPreviewFrame = 0;
static framesize_t currentFrameSize = FRAMESIZE_VGA;
static String announcedAddress;
static uint32_t announcedGeneration = 0;
static unsigned long lastPreviewAnnounce = 0;

static constexpr char STREAM_CONTENT_TYPE[] = "multipart/x-mixed-replace;boundary=frame";
static constexpr char STREAM_BOUNDARY[] = "\r\n--frame\r\n";
static constexpr char STREAM_PART[] = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

static camera_fb_t* freshFrame() {
  camera_fb_t* stale = esp_camera_fb_get();
  if (stale) esp_camera_fb_return(stale);
  return esp_camera_fb_get();
}

static esp_err_t indexHandler(httpd_req_t* req) {
  static constexpr char html[] = R"HTML(<!doctype html>
<html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Smart Parking Camera</title><style>body{font:18px sans-serif;max-width:960px;margin:24px auto;padding:16px;background:#14232a;color:#fff}img{width:100%;background:#000;border-radius:8px}button{padding:12px 16px;margin:12px 8px 12px 0;cursor:pointer}#status{min-height:24px}</style>
<h1>Smart Parking Camera</h1><p>Luồng MJPEG trực tiếp (esp_http_server).</p>
<img id="frame" src="/stream" alt="Anh camera">
<div><button onclick="start()">Xem trực tiếp</button><button onclick="freeze()">Chụp / Đứng hình</button></div>
<p id="status">Đang phát luồng trực tiếp...</p>
<script>const img=document.getElementById('frame'),st=document.getElementById('status');
function start(){img.src='/stream?t='+Date.now();st.textContent='Đang phát luồng trực tiếp...';}
function freeze(){img.src='/snapshot?t='+Date.now();st.textContent='Đã đứng hình tại khoảnh khắc này';}</script></html>)HTML";
  httpd_resp_set_type(req, "text/html; charset=utf-8");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  return httpd_resp_send(req, html, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t snapshotHandler(httpd_req_t* req) {
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  if (!cameraReady) {
    httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Camera not ready");
    return ESP_FAIL;
  }
  if (captureActive) {
    httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Camera busy capturing");
    return ESP_FAIL;
  }
  if (!cameraMutex || xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(500)) != pdTRUE) {
    httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Camera busy");
    return ESP_FAIL;
  }
  camera_fb_t* fb = freshFrame();
  if (!fb) {
    xSemaphoreGive(cameraMutex);
    httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Capture failed");
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, "image/jpeg");
  const esp_err_t res = httpd_resp_send(req, reinterpret_cast<const char*>(fb->buf), fb->len);
  esp_camera_fb_return(fb);
  xSemaphoreGive(cameraMutex);
  return res;
}

static esp_err_t streamHandler(httpd_req_t* req) {
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  if (!cameraReady) {
    httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Camera not ready");
    return ESP_FAIL;
  }
  esp_err_t res = httpd_resp_set_type(req, STREAM_CONTENT_TYPE);
  if (res != ESP_OK) return res;
  char partHeader[64];
  while (true) {
    if (captureActive) {
      vTaskDelay(pdMS_TO_TICKS(50));
      continue;
    }
    if (!cameraMutex || xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(100)) != pdTRUE) {
      vTaskDelay(pdMS_TO_TICKS(20));
      continue;
    }
    camera_fb_t* fb = esp_camera_fb_get();
    if (!fb) {
      xSemaphoreGive(cameraMutex);
      vTaskDelay(pdMS_TO_TICKS(50));
      continue;
    }
    const int headerLen = snprintf(partHeader, sizeof(partHeader), STREAM_PART, static_cast<unsigned int>(fb->len));
    res = httpd_resp_send_chunk(req, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY));
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, partHeader, headerLen);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, reinterpret_cast<const char*>(fb->buf), fb->len);
    esp_camera_fb_return(fb);
    xSemaphoreGive(cameraMutex);
    if (res != ESP_OK) break;
    vTaskDelay(pdMS_TO_TICKS(50));
  }
  return res;
}

static void initializePreview() {
  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.server_port = 8081;
  config.ctrl_port = 32769;
  config.task_priority = 1;
  config.stack_size = 6144;
  config.send_wait_timeout = 2;
  config.recv_wait_timeout = 2;
  config.lru_purge_enable = true;
  if (httpd_start(&previewServer, &config) == ESP_OK) {
    const httpd_uri_t indexUri = {"/", HTTP_GET, indexHandler, nullptr};
    const httpd_uri_t snapUri = {"/snapshot", HTTP_GET, snapshotHandler, nullptr};
    const httpd_uri_t streamUri = {"/stream", HTTP_GET, streamHandler, nullptr};
    httpd_register_uri_handler(previewServer, &indexUri);
    httpd_register_uri_handler(previewServer, &snapUri);
    httpd_register_uri_handler(previewServer, &streamUri);
  }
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
  config.frame_size = psramFound() ? FRAMESIZE_VGA : FRAMESIZE_CIF;
  config.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  config.jpeg_quality = 12;
  config.fb_count = 1;
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  const esp_err_t result = esp_camera_init(&config);
  if (result == ESP_OK) {
    if (sensor_t* sensor = esp_camera_sensor_get()) {
      sensor->set_hmirror(sensor, 1);
    }
  }
  Serial.printf("[Camera] Initialization=0x%X PSRAM=%s\n", result, psramFound() ? "yes" : "no");
  return result == ESP_OK;
}

static void setFrameSize(framesize_t size) {
  if (currentFrameSize == size) return;
  if (sensor_t* sensor = esp_camera_sensor_get()) {
    sensor->set_framesize(sensor, size);
    currentFrameSize = size;
  }
}

static void receive(String& topic, String& payload) {
  if (topic.endsWith("/preview")) {
    previewUntil = millis() + 8000;
    return;
  }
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
  captureActive = true;
  captureExpiry = time(nullptr) + 120;
}

static void finishUpload() {
  if (uploadImage) {
    if (cameraMutex && xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(500)) == pdTRUE) {
      esp_camera_fb_return(uploadImage);
      xSemaphoreGive(cameraMutex);
    } else {
      esp_camera_fb_return(uploadImage);
    }
    uploadImage = nullptr;
  }
  uploadedBytes = 0;
  captureId = "";
  captureActive = false;
}

static void writeUint32(uint8_t* field, uint32_t value) {
  for (int index = 3; index >= 0; --index) {
    field[index] = value & 0xff;
    value >>= 8;
  }
}

static void uploadChunk() {
  if (!uploadImage) {
    if (!cameraMutex || xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(200)) != pdTRUE) {
      lastAttempt = millis();
      return;
    }
    setFrameSize(psramFound() ? FRAMESIZE_VGA : FRAMESIZE_CIF);
    uploadImage = freshFrame();
    xSemaphoreGive(cameraMutex);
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
  cameraMutex = xSemaphoreCreateMutex();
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
  if (Serial.available() && Serial.read() == 'w') {
    if (captureId.isEmpty()) transport.openWifiSetup();
    if (transport.setupActive()) Serial.println("[Preview] AP: http://192.168.4.1:8081");
    if (WiFi.status() == WL_CONNECTED) {
      Serial.printf("[Preview] Open http://%s:8081\n", WiFi.localIP().toString().c_str());
    }
  }
  const String address = WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString() : "";
  if (!address.isEmpty() && address != announcedAddress) {
    announcedAddress = address;
    Serial.printf("[Preview] Open http://%s:8081\n", address.c_str());
  }
  if (!address.isEmpty() && transport.connected() &&
      (announcedGeneration != transport.generation() || announcedAddress != address ||
       millis() - lastPreviewAnnounce >= 10000)) {
    const String url = String("{\"url\":\"http://") + address + ":8081\"}";
    if (transport.send("preview-url", url)) {
      announcedAddress = address;
      announcedGeneration = transport.generation();
      lastPreviewAnnounce = millis();
    }
  }
  if (!captureId.isEmpty() && time(nullptr) >= captureExpiry) {
    finishUpload();
  }
  if (cameraReady && !captureActive && captureId.isEmpty() && transport.connected() &&
      previewUntil && static_cast<long>(previewUntil - millis()) > 0 &&
      millis() - lastPreviewFrame >= 160) {
    lastPreviewFrame = millis();
    if (cameraMutex && xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
      setFrameSize(FRAMESIZE_QVGA);
      camera_fb_t* fb = esp_camera_fb_get();
      if (fb) {
        if (fb->len > 0 && fb->len <= imageChunkSize) {
          transport.send("preview-frame", fb->buf, fb->len);
        }
        esp_camera_fb_return(fb);
      }
      xSemaphoreGive(cameraMutex);
    }
  } else if (cameraReady && !captureId.isEmpty() && transport.connected() && millis() - lastAttempt >= 800) {
    uploadChunk();
  }
  delay(10);
}
