
import asyncio
import edge_tts # type: ignore
from pathlib import Path

VOICE = "vi-VN-HoaiMyNeural"

messages = {
    "welcome": "Chào mừng quý khách đến với bãi đỗ xe thông minh.",
    "scan_card": "Vui lòng quét thẻ để vào bãi.",
    "card_success": "Xác nhận thẻ thành công. Mời quý khách di chuyển.",
    "card_error": "Thẻ không hợp lệ. Vui lòng thử lại.",
    "available": "Bãi đỗ xe còn chỗ. Mời quý khách vào.",
    "full": "Bãi đỗ xe đã đầy. Vui lòng quay lại sau.",
    "park_success": "Xe đã vào vị trí. Cảm ơn quý khách.",
    "warning": "Cảnh báo! Vui lòng dừng xe.",
    "exit": "Vui lòng quét thẻ để thanh toán phí gửi xe.",
    "payment_qr": "Vui lòng quét mã QR trên màn hình để thanh toán.",
    "payment_success": "Thanh toán thành công. Cảm ơn quý khách!",
    "payment_failed": "Thanh toán chưa thành công. Vui lòng thử lại."
}

async def main():
    output = Path("audio")
    output.mkdir(exist_ok=True)

    for name, text in messages.items():
        tts = edge_tts.Communicate(
            text=text,
            voice=VOICE,
            rate="-5%"
        )
        await tts.save(str(output / f"{name}.mp3"))
        print(f"Created: {name}.mp3")

asyncio.run(main())
