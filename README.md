# Smart Parking

## Chế độ chạy và âm thanh

### Cấu hình Wi-Fi bằng điện thoại

ESP32-CAM được nạp bằng project `firmware/camera` (COM6). Camera có trang
xem ảnh tại `http://<IP-camera>:8081`, tài khoản `camera`; mật khẩu ngẫu nhiên
được in trên Serial 115200 mỗi lần khởi động. Gửi `w` để xem lại thông tin
và mở cấu hình Wi-Fi. Trước khi vào mạng LAN, có thể dùng
`http://192.168.4.1:8081` khi đang nối AP `Parking-cam-01`. Mật khẩu AP và
mật khẩu xem ảnh là hai mã riêng. Trang hỗ trợ chụp một ảnh hoặc cập nhật
ảnh mỗi giây; yêu cầu chụp của lượt gửi xe được ưu tiên hơn xem thử.

Wi-Fi được cấu hình qua portal và lưu trong NVS; các macro Wi-Fi cũ trong
file secrets không còn được dùng để kết nối. Lần đầu khởi động, ESP32 phát
`Parking-gate-01` (tên theo ID thiết bị). Đọc mật khẩu ngẫu nhiên trên OLED
hoặc Serial 115200, kết nối mạng đó và mở `http://192.168.4.1`. Nhập tên
mạng Wi-Fi 2.4 GHz và mật khẩu, chọn **Kết nối và lưu**. Sau khi kết nối
thành công, AP cấu hình tắt; khởi động lại sẽ dùng mạng đã lưu. Nếu sai
mật khẩu, AP vẫn mở để nhập lại, cấu hình đã lưu trước đó được giữ nguyên.

Khi mất mạng liên tục 30 giây, AP tự mở lại lúc cổng không bận. Gửi ký tự
`w` qua Serial để mở portal khi cần đổi mạng; không mở giữa lượt xe đang
qua cổng. Không cần nạp lại firmware chỉ để đổi Wi-Fi. MQTT vẫn phải trỏ
đến địa chỉ máy chủ mà mạng mới truy cập được.

`PARKING_SENSOR_TEST=0` trong `include/config.h` chạy nghiệp vụ qua backend;
đặt `1` để quay lại chế độ thử phần cứng. Chưa cấu hình MQTT thì barie giữ đóng.

Với broker LAN được cung cấp trong project:

```powershell
docker compose -f compose.yaml -f compose.local.yaml up --build -d
```

Broker LAN yêu cầu tài khoản trong `.env`, dùng cổng 1883 và chỉ dành cho mạng
thử nghiệm tin cậy. ESP32 dùng IP LAN của máy tính trong `parking_secrets.h`,
backend dùng hostname Docker `mqtt`. Khi IP máy tính thay đổi cần cập nhật
`MQTT_BIND_ADDRESS` và cấu hình firmware. Với HiveMQ/TLS dùng compose gốc.

Âm thanh được xếp hàng tối đa 6 file, chống lặp trong 2 giây; cảnh báo ưu tiên
có thể ngắt lời đang phát. Xe đến nhắc `scan_card`; duyệt vào phát `welcome`;
xe qua cổng vào phát `park_success`; hiện QR phát `payment_qr`; backend xác
nhận tiền phát `payment_success`; xe qua cổng ra phát `exit`. Thẻ lỗi phát
`card_error`, bãi đầy phát `full`, biển số cần duyệt phát `warning`. Khi có
camera, chấp nhận thẻ và chờ ảnh phát `card_success`. `available.mp3` được
giữ làm tùy chọn, không phát nối tiếp lời chào mặc định.

Đơn thanh toán chờ quá `PAYMENT_TIMEOUT_SECONDS` (mặc định 300 giây) được
đánh dấu hết hạn, phát `payment_failed` và cho phép quẹt lại để tạo đơn mới.
Callback của đơn hết hạn không mở cổng. `park_success` xác nhận xe qua cổng,
không khẳng định xe đã đỗ đúng ô. Khi cảm biến mất số đo lúc mở, giữ barie mở.
Không có xác nhận thanh toán tự động chỉ từ việc hiển thị QR.

Kiểm tra nghiệp vụ âm thanh: `python -m unittest discover -s test -p "test_*.py"`.

`src/` chứa firmware ESP32 điều khiển RC522, bốn cảm biến IR, OLED, loa và servo. `firmware/camera/` là project PlatformIO riêng cho AI Thinker ESP32-CAM. `backend/app/` chứa API, nghiệp vụ vào–ra, MQTT và lưu ảnh. `database/` chứa migration PostgreSQL. `frontend/` là trang quản lý React + Vite. MinIO lưu JPEG trong bucket riêng tư.

## Chạy backend và giao diện

1. Sao chép `.env.example` thành `.env`. Đặt mật khẩu PostgreSQL, mã truy cập quản lý, mật khẩu MinIO và thông tin HiveMQ. HiveMQ Cloud dùng TLS; giữ `MQTT_TLS=true` và nhập hostname, cổng, username, password từ cluster. Với broker thử nghiệm trong mạng riêng, có thể chọn `MQTT_TLS=false` và cổng `1883`.
2. Chạy `docker compose up --build -d`. Mở `http://localhost:8080` và nhập `ADMIN_TOKEN`. OpenAPI ở `/docs`. Backend tự chạy các migration chưa áp dụng.
3. Đăng ký UID trong trang quản lý. Khi ESP32 gửi snapshot, trạng thái bốn ô chuyển từ chưa biết sang trống hoặc có xe. Chọn ô và nhập biển số trong chi tiết lượt khi chạy bản không camera.
4. Với thiết bị cần gọi API từ mạng LAN, đặt `API_BIND_ADDRESS` thành địa chỉ máy chủ mà camera truy cập được. Dùng HTTPS và CA của máy chủ ở môi trường triển khai.

### Phát triển giao diện với Vite

Giữ backend chạy trên cổng `8080`. Dùng Node.js 22.12 trở lên:

```powershell
cd frontend
npm ci
npm run dev
```

Mở `http://localhost:5174`. Vite chuyển `/api` và `/healthz` đến backend. Nếu backend chạy ở cổng khác, đặt `PARKING_API_TARGET=http://127.0.0.1:<cổng>` trong `frontend/.env.local`. `docker compose up --build -d` chạy bản React đã build tại `http://localhost:8080`.

## Cấu hình thiết bị

- **ESP32 cổng:** Sao chép `include/parking_secrets.example.h` thành `include/parking_secrets.h`. Điền Wi-Fi, thông tin broker, CA của broker và `PARKING_DEVICE_ID` khớp `GATE_DEVICE_ID`. Build và nạp firmware ở thư mục gốc. Nạp `uploadfs` để ESP32 có các file MP3. Khi chưa có cấu hình MQTT, firmware chạy chế độ thử RFID/OLED cũ.
- **ESP32-CAM:** Sao chép `firmware/camera/include/camera_secrets.example.h` thành `camera_secrets.h` cùng thư mục. Đặt ID khớp `CAMERA_ID`, URL backend, `CAMERA_TOKEN` và CA. Build/nạp từ `firmware/camera/`. Bật `CAMERA_ENABLED=true` sau khi camera đã kết nối. Backend chạy Tesseract và đưa ảnh mờ hoặc biển ra không khớp vào màn hình duyệt. Điều chỉnh góc camera cho biển số chiếm phần lớn ảnh.
- **Broker:** Cho thiết bị cổng publish `smart-parking/gate-01/events/+` và subscribe `smart-parking/gate-01/commands/+`. Cho camera subscribe `smart-parking/cam-01/commands/+`. Backend có quyền ngược lại cho các topic nó dùng. Thay ID trong các topic theo cấu hình. Các thông điệp MQTT dùng QoS 1, không retain. Giới hạn quyền theo từng tài khoản thiết bị.
- **Barie:** Cấu hình và thử cảm biến siêu âm ở vùng xe chạy qua. Firmware chỉ ghi nhận xe đã qua sau khi thấy vật cản rồi vùng đo ổn định trở lại. Khi đã mở, nếu cảm biến trả về khoảng cách không hợp lệ, giữ barie mở chờ có số đo hợp lệ. Cần kiểm chứng góc servo, ngưỡng cảm biến và tình huống mất điện trên mô hình trước khi chạy thực tế.

## Thanh toán

Điền `VIETQR_BANK_BIN`, `VIETQR_ACCOUNT_NO` và `PARKING_FEE_VND`. Firmware vẽ VietQR với mã đơn riêng của lượt gửi trên OLED. Để tự động xác nhận chuyển khoản, nối nhà cung cấp thực tế qua adapter gọi `POST /api/v1/payments/webhooks/signed`. Gửi JSON có `order_code`, `transaction_id`, `amount_vnd` và `status` bằng `paid`. Header `X-Payment-Signature` là HMAC-SHA256 dạng hex của **body nguyên gốc** bằng `PAYMENT_WEBHOOK_SECRET`. Adapter phải xác minh callback theo giao thức nhà cung cấp trước khi gọi API này. Chỉ mã QR không xác nhận được tiền đã về.

## Trạng thái và dữ liệu

Quẹt UID hợp lệ khi thẻ chưa có lượt mở để xin vào. Nếu đang có lượt trong bãi, quẹt lại để xin ra. Quẹt trong khi barie đang xử lý được bỏ qua. Sau khi thanh toán, backend gửi lệnh mở ra. Giờ vào và giờ ra chỉ được ghi khi thiết bị báo đã qua cổng. `event_id` chống trùng trong PostgreSQL. Lệnh có `command_id` và `expires_at`. Các giao dịch tạo lệnh cùng lúc cập nhật bảng nghiệp vụ để không gửi lệnh cho dữ liệu chưa lưu.

IR cập nhật số chỗ trống. Nhân viên gán ô cho lượt gửi trên giao diện, vì IR không xác định được UID của xe. Mỗi lượt có thể có nhiều lần chụp ở cả hai chiều; ảnh được tải theo `capture_id` riêng để không nhầm lượt.
#   S m a r t - P a r k i n g  
 