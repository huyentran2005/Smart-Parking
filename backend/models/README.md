# Nhận diện biển số với ONNX Runtime CPU

Đặt hai file `LP_detector_nano_61.onnx` và `LP_ocr_nano_62.onnx` trong thư mục này. Backend Docker sao chép chúng vào `/srv/models` khi build. Gói backend cần ONNX Runtime CPU để chạy hai model. PyTorch và mã nguồn YOLOv5 chỉ dùng ở máy xuất model.

## Xuất model

1. Chuẩn bị hai checkpoint Nano trong [thư mục model của dự án nguồn](https://github.com/trungdinh22/License-Plate-Recognition/tree/main/model), cùng mã nguồn [YOLOv5 v7.0](https://github.com/ultralytics/yolov5/tree/v7.0) và các thư viện Python của YOLOv5. Cài thêm PyTorch 2.8.x và `onnx==1.19.1` trong môi trường xuất model.
2. Chạy từ thư mục gốc Smart Parking, truyền đường dẫn thật đến thư mục mã nguồn và thư mục trọng số.

   ```powershell
   python scripts/export_plate_onnx.py --yolov5 'C:\path\yolov5-7.0' --weights 'C:\path\weights'
   ```

## Dùng trên VPS

Chép cả hai file ONNX vào `backend/models/` trên VPS. Git bỏ qua hai file trọng số đã xuất nên cần chép cùng mã nguồn khi triển khai.

Khi sẵn sàng nhận ảnh từ thiết bị, đặt `CAMERA_ENABLED=true` trong `.env` và cấu hình MQTT như hướng dẫn ở README gốc. Số luồng CPU mặc định là 2 và có thể chỉnh bằng `OCR_CPU_THREADS`.

Chạy lại backend bằng `docker compose up -d --build backend`. Nếu dùng broker LAN, giữ nguyên cả hai tùy chọn `-f compose.yaml -f compose.local.yaml` của lệnh triển khai hiện tại. Backend kiểm tra và nạp cả hai model lúc khởi động khi bật camera.

Để thử nhận diện độc lập trên Windows, cài các thư viện trong `backend/requirements.txt`, rồi truyền đường dẫn ảnh JPEG vào hàm nhận diện. Lệnh chỉ in kết quả, không lưu ảnh.

```powershell
python -c "from pathlib import Path; import sys; from backend.app.storage import recognize_plate; print(recognize_plate(Path(sys.argv[1]).read_bytes()))" '.\bien-so.jpg'
```
