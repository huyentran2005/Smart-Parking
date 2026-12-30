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

1. Sao chép `.env.example` thành `.env`. Đặt mật khẩu PostgreSQL, MinIO và thông tin broker. Với HiveMQ Cloud, giữ `MQTT_TLS=true` và nhập hostname, cổng, username, password từ cluster. Với broker thử nghiệm trong mạng riêng, đặt `MQTT_TLS=false` và cổng `1883`.
2. Cấu hình tài khoản quản trị và SMTP như bên dưới. Chạy `docker compose up --build -d`, rồi đăng nhập tại `http://localhost:8080`. OpenAPI ở `/docs`. Backend tự chạy các migration chưa áp dụng.
3. Mở tab **Đăng ký thẻ**, quẹt thẻ mới và bấm **Đăng ký thẻ** bên cạnh UID vừa hiện dưới mục **Thẻ mới chưa đăng ký**. Khi ESP32 gửi snapshot, trạng thái bốn ô chuyển từ chưa biết sang trống hoặc có xe. Khi xe đã vào, có thể gán ô và nhập biển số trong chi tiết lượt. Ô đỗ được gán cho lượt gửi, còn thẻ có thể dùng lại ở ô khác trong lượt sau.
4. Nếu cần mở trang quản lý từ máy khác trong mạng LAN, đặt `API_BIND_ADDRESS` thành địa chỉ LAN của máy chủ.

### Đăng nhập và đăng ký bằng email

- Tạo khóa ngẫu nhiên bằng `python -c "import secrets; print(secrets.token_urlsafe(32))"` và đặt vào `JWT_SECRET`. Đặt `ADMIN_EMAIL` và `ADMIN_PASSWORD` (12–128 ký tự) để backend tạo tài khoản quản trị đầu tiên khi khởi động. Các giá trị khởi tạo này chỉ dùng khi chưa có quản trị viên.
- Đặt `PUBLIC_APP_URL` là địa chỉ giao diện mà người nhận email có thể mở. Cấu hình `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, `SMTP_SECURITY` và thông tin SMTP nếu máy chủ thư yêu cầu. Dùng `starttls` với cổng 587 hoặc `ssl` với cổng 465 theo nhà cung cấp.
- Chọn **Đăng ký bằng email**, mở liên kết xác minh trong vòng 30 phút và đặt mật khẩu. Quản trị viên duyệt tài khoản ở tab **Tài khoản**. JWT dùng cho API quản lý và WebSocket, có thời hạn một giờ.

### Thử luồng gửi xe khi tắt camera

Giữ `CAMERA_ENABLED=false` khi thử luồng gửi xe. Đăng ký thẻ, xác nhận bãi còn chỗ, quẹt thẻ vào, cho xe qua barie, rồi quẹt lại để lấy QR. Sau khi nhân viên xác nhận đã nhận tiền trên web, cho xe qua barie ra và kiểm tra lượt đã đóng. Có thể nhập biển số và gán ô từ trang quản lý.

Thử camera riêng bằng trang xem ảnh tại `http://<IP-camera>:8081`. Lấy mật khẩu xem ảnh từ Serial 115200, rồi chọn **Chụp một ảnh** để kiểm tra ảnh và góc lắp.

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
- **ESP32-CAM:** Sao chép `firmware/camera/include/camera_secrets.example.h` thành `camera_secrets.h` cùng thư mục. Đặt ID khớp `CAMERA_ID`, cấu hình broker và CA của broker khi dùng TLS. Đặt `CAMERA_API_TOKEN` trong firmware cùng giá trị với `CAMERA_TOKEN` ở backend để ký từng gói JPEG. Build/nạp từ `firmware/camera/` và bật `CAMERA_ENABLED=true`. Camera gửi JPEG tối đa 2.000.000 byte qua MQTT, chia thành các phần 8 KiB. Backend ghép ảnh, lưu vào MinIO, đọc biển bằng hai model Nano ONNX và đưa ảnh mờ hoặc biển ra không khớp vào màn hình duyệt. Xem [cách chuẩn bị model ONNX](backend/models/README.md).
- **Broker:** Cho thiết bị cổng publish `smart-parking/gate-01/events/+` và subscribe `smart-parking/gate-01/commands/+`. Cho camera subscribe `smart-parking/cam-01/commands/+` và publish `smart-parking/cam-01/events/image-chunk`. Backend có quyền ngược lại cho các topic nó dùng. Thay ID trong các topic theo cấu hình. Các thông điệp MQTT dùng QoS 1, không retain. Giới hạn quyền theo từng tài khoản thiết bị.
- **Barie:** Cấu hình và thử cảm biến siêu âm ở vùng xe chạy qua. Firmware chỉ ghi nhận xe đã qua sau khi thấy vật cản rồi vùng đo ổn định trở lại. Khi đã mở, nếu cảm biến trả về khoảng cách không hợp lệ, giữ barie mở chờ có số đo hợp lệ. Cần kiểm chứng góc servo, ngưỡng cảm biến và tình huống mất điện trên mô hình trước khi chạy thực tế.

## Thanh toán

Điền `VIETQR_BANK_BIN`, `VIETQR_ACCOUNT_NO` và `PARKING_FEE_VND`. OLED và mục **Lượt gửi xe → Xem QR** hiển thị VietQR của cùng đơn. Nhân viên đăng nhập, mở **Kiểm tra thanh toán** và đối chiếu giao dịch báo có trong app ngân hàng với số tiền và nội dung chuyển khoản trên web. Bấm **Xác nhận đã nhận tiền** để ghi trạng thái, lưu tài khoản xác nhận và cho phép mở barie ra. Chọn **Chưa nhận tiền** nếu đơn vẫn cần chờ. Đơn đã hết hạn cần được đối soát theo mã đơn cũ.

## Trạng thái và dữ liệu

Quẹt UID hợp lệ khi thẻ chưa có lượt mở để xin vào. Nếu đang có lượt trong bãi, quẹt lại để xin ra. Quẹt trong khi barie đang xử lý được bỏ qua. Sau khi thanh toán, backend gửi lệnh mở ra. Giờ vào và giờ ra chỉ được ghi khi thiết bị báo đã qua cổng. `event_id` chống trùng trong PostgreSQL. Lệnh có `command_id` và `expires_at`. Các giao dịch tạo lệnh cùng lúc cập nhật bảng nghiệp vụ để không gửi lệnh cho dữ liệu chưa lưu.

IR cập nhật số chỗ trống. Nhân viên gán ô cho lượt gửi trên giao diện, vì IR không xác định được UID của xe. Mỗi lượt có thể có nhiều lần chụp ở cả hai chiều; ảnh được tải theo `capture_id` riêng để không nhầm lượt.
#   S m a r t - P a r k i n g  
 
