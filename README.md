# Smart Parking

Hệ thống quản lý bãi đỗ xe thông minh kết hợp **ESP32 cổng**, **ESP32-CAM**, **FastAPI + ONNX OCR**, **PostgreSQL**, **MinIO**, **MQTT (Mosquitto/HiveMQ)** và giao diện web **React + Vite**.

## Tính năng chính

- **Kiểm soát vào/ra bằng thẻ RFID (RC522)**: Quẹt thẻ lần 1 để vào bãi, quẹt lại cùng thẻ đó để ra bãi. Thẻ lạ chưa đăng ký tự động xuất hiện trong hàng chờ đăng ký trên web (10 phút).
- **Nhận diện biển số xe (ONNX Runtime)**: Sử dụng 2 model `LP_detector_nano_61.onnx` và `LP_ocr_nano_62.onnx` chạy trên CPU; tự động xác nhận nếu độ tin cậy đạt ngưỡng (`OCR_MIN_CONFIDENCE`, mặc định `0.8`) và khớp định dạng biển, hoặc chuyển sang duyệt thủ công.
- **Xem camera trực tiếp (realtime) ngay trên web**:
  - Khi quẹt thẻ vào/ra, thẻ ảnh trên tab **Ảnh vào/ra** tự bật luồng xem trực tiếp (ESP32-CAM đẩy khung `QVGA` qua MQTT → Backend `GET /api/v1/camera/frame`, không cần nhập IP hay mở cổng router).
  - Bấm **Chụp** để ESP32-CAM chụp ảnh `VGA` (`640×480`) chạy OCR và hiển thị kết quả; bấm **Chụp lại** để quay về chế độ realtime và thay thế ảnh cũ.
- **Theo dõi 4 ô đỗ bằng cảm biến hồng ngoại (IR) & tự động gán ô**:
  - Cập nhật trạng thái `A1–A4` thời gian thực lên dashboard qua WebSocket (`/api/v1/live`).
  - Khi xe vào bãi, ESP32 cổng phát hiện ô trống vừa có xe ổn định (`>= 400ms`, tổng số ô có xe thực sự tăng lên) và gửi kèm `sensor_channel` để backend tự gán ô cho lượt gửi (vẫn cho phép chỉnh sửa tay trên web).
- **Thanh toán VietQR & xác nhận thủ công**: Tạo mã VietQR chuẩn NAPAS hiển thị đồng thời trên OLED cổng và giao diện web; nhân viên đối chiếu giao dịch ngân hàng và bấm xác nhận đã nhận tiền để mở barie ra.
- **Điều khiển barie an toàn**: Cảm biến siêu âm `HC-SR04` theo dõi xe qua cổng, tự chặn lệnh đóng khi có vật cản hoặc mất tín hiệu, hỗ trợ mở/đóng barie thủ công trên web.
- **Màn hình OLED & loa thông báo I2S**:
  - Khi xe tiến đến cổng mà bãi đã đầy, phát `/full.mp3` và hiện thông báo lên OLED ngay trước khi quẹt thẻ.
  - Mọi thông báo `/notice` từ backend hiển thị trên OLED 2,5 giây; số chỗ trống chỉ cập nhật lại sau khi xe đã ra hẳn và barie đóng.
- **Phân quyền tài khoản**: Xác minh đăng ký qua email (SMTP), mật khẩu băm bằng Argon2, xác thực JWT (`HS256`, 1 giờ), phân quyền `admin` (cài đặt, duyệt/khóa tài khoản) và `operator` (vận hành).
- **Mạch cảnh báo cháy nổ độc lập (mô hình vật lý)**: Cụm cảm biến lửa – relay – còi – bơm nước mini chạy độc lập, không đấu chung ESP32 để tránh quá tải chân GPIO và sụt áp nguồn.

---

## Cấu trúc dự án

| Thư mục / Tệp | Mô tả |
| :--- | :--- |
| `src/`, `include/` | Firmware ESP32 cổng (RC522, 4 IR, HC-SR04, servo, OLED SSD1306, loa I2S MAX98357A, MQTT). |
| `firmware/camera/` | Project PlatformIO riêng cho **AI Thinker ESP32-CAM** (OV2640, preview MQTT + HTTP, upload JPEG 8 KiB ký HMAC-SHA256). |
| `lib/ParkingTransport/` | Thư viện dùng chung cho ESP32 cổng và ESP32-CAM: Wi-Fi provisioning portal (`ParkingWifiSetup`) và MQTT client. |
| `backend/app/` | FastAPI API, xác thực JWT/Argon2, workflow vào/ra, MQTT bridge, ONNX OCR, VietQR, lưu ảnh MinIO, WebSocket `LISTEN/NOTIFY`. |
| `backend/models/` | Thư mục chứa 2 model ONNX (`LP_detector_nano_61.onnx`, `LP_ocr_nano_62.onnx`). Xem [backend/models/README.md](backend/models/README.md). |
| `database/` | Các file migration PostgreSQL (`001`–`011`), tự chạy khi backend khởi động. |
| `frontend/` | Giao diện quản lý React + Vite. |
| `audio/` | Các tệp MP3 thông báo (nạp lên LittleFS của ESP32 cổng; tạo bằng `create_sound.py`). |
| `test/` | Bộ kiểm thử đơn vị cho workflow nghiệp vụ (`test_workflow_audio.py`). |

---

## 1. Chạy Backend, Database, MinIO & MQTT (Docker)

1. Sao chép `.env.example` thành `.env` và điền đầy đủ thông tin:
   - Mật khẩu `POSTGRES_PASSWORD`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`.
   - Tài khoản quản trị ban đầu: `JWT_SECRET` (tối thiểu 32 byte), `ADMIN_EMAIL`, `ADMIN_PASSWORD` (12–128 ký tự).
   - Thông tin VietQR: `VIETQR_BANK_BIN`, `VIETQR_ACCOUNT_NO`, `PARKING_FEE_VND`, `PAYMENT_TIMEOUT_SECONDS` (mặc định `300`).
   - Camera: `CAMERA_ENABLED=true`, `CAMERA_ID=cam-01`, `CAMERA_TOKEN` (khớp `CAMERA_API_TOKEN` trên ESP32-CAM).
   - MQTT:
     - **Chạy Mosquitto cục bộ (LAN)**: đặt `MQTT_HOST=mqtt`, `MQTT_PORT=1883`, `MQTT_TLS=false`, `MQTT_BIND_ADDRESS=<IP-LAN-máy-tính>`, `MQTT_USERNAME`, `MQTT_PASSWORD`.
     - **Chạy HiveMQ Cloud (TLS)**: đặt `MQTT_TLS=true`, `MQTT_PORT=8883` và thông tin cluster.
   - SMTP (tùy chọn cho tính năng đăng ký nhân viên qua email): `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`.

2. Khởi động toàn bộ dịch vụ:
   - Với **Mosquitto LAN cục bộ**:
     ```powershell
     docker compose -f compose.yaml -f compose.local.yaml up -d --build
     ```
   - Với **broker ngoài (HiveMQ/TLS)**:
     ```powershell
     docker compose up -d --build
     ```

3. Kiểm tra trạng thái & truy cập:
   - Health check: `http://127.0.0.1:8080/healthz` (cần trả về `{"ready":true,"mqtt_connected":true}`).
   - Giao diện quản lý: `http://127.0.0.1:8080/`
   - Tài liệu OpenAPI: `http://127.0.0.1:8080/docs`

---

## 2. Nạp firmware cho ESP32 cổng và ESP32-CAM

### ESP32 cổng (`D:\Smart Parking`)
1. Sao chép `include/parking_secrets.example.h` thành `include/parking_secrets.h` và điền thông tin MQTT (`PARKING_MQTT_HOST` là IP LAN máy tính nếu dùng Mosquitto cục bộ, `PARKING_DEVICE_ID="gate-01"`).
2. Kiểm tra `include/config.h`: đặt `#define PARKING_SENSOR_TEST 0` để chạy nghiệp vụ (đặt `1` để thử phần cứng qua Serial).
3. Kiểm tra cổng COM trong `platformio.ini` (mặc định `COM5`, `upload_speed = 115200`), sau đó nạp firmware + âm thanh LittleFS:
   ```powershell
   pio run -t upload-all
   ```
   *(Nếu chỉ sửa code mà không đổi file MP3, chỉ cần chạy `pio run -t upload`; nếu cần nạp riêng âm thanh, chạy `pio run -t uploadfs`.)*

### ESP32-CAM (`D:\Smart Parking\firmware\camera`)
1. Sao chép `firmware/camera/include/camera_secrets.example.h` thành `camera_secrets.h`, điền `CAMERA_MQTT_HOST`, `CAMERA_MQTT_PORT`, `CAMERA_MQTT_USER`, `CAMERA_MQTT_PASSWORD`, `CAMERA_DEVICE_ID="cam-01"` và `CAMERA_API_TOKEN` (trùng `CAMERA_TOKEN` trong `.env`).
2. Kiểm tra cổng COM trong `firmware/camera/platformio.ini` (mặc định `COM6`), đưa mạch vào chế độ nạp (nối `GPIO 0` xuống `GND` hoặc giữ nút BOOT) và chạy:
   ```powershell
   cd "firmware\camera"
   pio run -t upload
   ```
3. Rút `GPIO 0` khỏi `GND`, bấm **RST** và mở Serial Monitor kiểm tra (`pio device monitor -b 115200`).

### Cấu hình Wi-Fi qua Portal (không cần nạp lại code)
Cả ESP32 cổng và ESP32-CAM lưu Wi-Fi trong **NVS** (`Preferences`).
- Lần đầu khởi động (hoặc khi mất Wi-Fi 30 giây, hoặc khi gõ phím `w` + Enter qua Serial Monitor `115200`), mạch phát điểm Wi-Fi AP:
  - ESP32 cổng: `Parking-gate-01`
  - ESP32-CAM: `Parking-cam-01`
- Xem mật khẩu AP ngẫu nhiên trên OLED hoặc Serial Monitor, kết nối điện thoại/laptop vào AP đó và mở `http://192.168.4.1` để chọn mạng Wi-Fi 2.4 GHz và lưu.

---

## 3. Phát triển giao diện & Kiểm thử

### Chạy Frontend dev (Node.js >= 22)
Giữ backend chạy tại cổng `8080`:
```powershell
cd frontend
npm ci
npm run dev
```
Truy cập `http://127.0.0.1:5174` (Vite tự proxy `/api` và `/healthz` sang `127.0.0.1:8080`; đổi đích qua `PARKING_API_TARGET` trong `frontend/.env.local`).

### Chạy kiểm thử đơn vị (Backend)
```powershell
docker run --rm -v "${PWD}:/proj:ro" -w /proj smartparking-backend:latest python -m unittest discover -s test -p "test_*.py" -v
```

---

## Giao thức MQTT chính

| Hướng | Topic | Nội dung |
| :--- | :--- | :--- |
| ESP32 cổng → Backend | `smart-parking/gate-01/events/card-scan` | UID thẻ RFID và thời điểm quẹt |
| ESP32 cổng → Backend | `smart-parking/gate-01/events/slot-changed` | Kênh cảm biến IR `1–4` và trạng thái `occupied` |
| ESP32 cổng → Backend | `smart-parking/gate-01/events/vehicle-passed` | Xác nhận xe qua cổng (`entry`/`exit`, kèm `sensor_channel` chiều vào) |
| ESP32 cổng → Backend | `smart-parking/gate-01/events/gate-timeout` | Hết thời gian chờ xe qua cổng |
| ESP32 cổng → Backend | `smart-parking/gate-01/events/gate-control-result` | Kết quả lệnh đóng/mở barie thủ công |
| Backend → ESP32 cổng | `smart-parking/gate-01/commands/{entry-approved,exit-approved,show-payment,payment-expired,notice,manual-open,manual-close}` | Lệnh điều khiển cổng, hiển thị QR, thông báo OLED/loa |
| ESP32-CAM → Backend | `smart-parking/cam-01/events/image-chunk` | Gói JPEG 8 KiB kèm header 52 byte và chữ ký HMAC-SHA256 |
| ESP32-CAM → Backend | `smart-parking/cam-01/events/preview-frame` | Khung hình `QVGA` xem trực tiếp trên dashboard |
| Backend → ESP32-CAM | `smart-parking/cam-01/commands/{capture,preview}` | Yêu cầu chụp ảnh OCR (`capture_id`) hoặc bật luồng xem trực tiếp |
