#include "oled.h"
#include "config.h"

#include<WiFi.h>
#include<Wire.h>
#include<HTTPClient.h>
#include<Adafruit_GFX.h>
#include<Adafruit_SH110X.h>
#include<qrcode.h>
#include<cstring>

static Adafruit_SH1106G display(
    SCREEN_WIDTH,
    SCREEN_HEIGHT,
    &Wire,
    OLED_RESET
);

bool oled_init(){
    if (!Wire.begin(OLED_SDA, OLED_SCL)) {
        Serial.printf("[OLED] I2C begin failed (SDA=%d, SCL=%d)\n",
                      OLED_SDA, OLED_SCL);
        return false;
    }

    if(!display.begin(OLED_ADDRESS, true)){
        Serial.printf("[OLED] SH1106 init failed at 0x%02X (SDA=%d, SCL=%d)\n",
                      OLED_ADDRESS, OLED_SDA, OLED_SCL);
        const uint8_t addresses[] = {0x3C, 0x3D};
        for (uint8_t address : addresses) {
            Wire.beginTransmission(address);
            const uint8_t result = Wire.endTransmission();
            Serial.printf("[OLED] I2C probe 0x%02X: code %u\n", address, result);
        }
        return false;
    }

    display.clearDisplay();
    display.setTextColor(SH110X_WHITE);
    display.display();
    return true;
}

void oled_clear(){
    display.clearDisplay();
}

void print_text(const String &text){
    display.setTextSize(2);
    display.setCursor(22, 24);
    display.print(text);
}

void oled_print_sensor_test(const String &text){
    display.setTextSize(1);
    display.setCursor(0, 0);
    display.print(text);
}

void print_slot(int total_slot, int available_slot){
    // Dong 1
    display.setTextSize(1);
    display.setCursor(0, 8);
    display.print(String("Total: ")+ total_slot);

    // Dong 2
    display.setTextSize(1);
    display.setCursor(0, 24);
    display.print(String("Available: ") + available_slot);
}

void oled_print_card_uid(const String &uid) {
    display.setTextSize(1);
    display.setCursor(0, 8);
    display.print("RFID UID:");
    display.setCursor(0, 24);
    display.print(uid);
}

bool print_QR(const String &payload){
    // Tạo QR từ chuỗi payload

    if(payload.isEmpty()){
        Serial.println("[QR] Loi: payload rong -> return false");
        return false;
    }

    Serial.printf("[QR] Do dai payload: %u byte\n", payload.length());

    const uint16_t capacity[] = {
        0, 17, 32, 53, 78, 106,
        134, 154, 192, 230
    };

    uint8_t version = 0; 
    for (uint8_t v = 1; v <= 9; v++){
        if(payload.length() <= capacity[v]){
            version = v;
            break;
        }
    }

    if (version == 0){
        Serial.printf("[QR] Loi: payload qua dai (%u byte, toi da 230 byte) -> return false\n",
                      payload.length());
        return false;
    }

    const int quietZone = 4;
    const int scale = 1;
    const int modules = 17 + 4 * version;
    const int totalSize = (modules + 2* quietZone) * scale;

    if(totalSize > SCREEN_WIDTH || totalSize > SCREEN_HEIGHT){
        Serial.printf("[QR] Loi: QR %dx%d vuot man hinh %dx%d -> return false\n",
                      totalSize, totalSize, SCREEN_WIDTH, SCREEN_HEIGHT);
        return false;
    }

    uint16_t bufferSize = qrcode_getBufferSize(version);
    uint8_t *buffer = new uint8_t[bufferSize];

    if(buffer == nullptr){
        Serial.printf("[QR] Loi: khong cap phat duoc %u byte -> return false\n", bufferSize);
        return false;
    }

    QRCode qr;

    int8_t result = qrcode_initText( 
        &qr,
        buffer,
        version,
        ECC_LOW,
        payload.c_str()
    );

    if (result != 0){
        Serial.printf("[QR] Loi: qrcode_initText tra ve %d -> return false\n", result);
        delete []buffer;
        return false;
    }

    int startX = (SCREEN_WIDTH - totalSize) / 2;
    int startY = (SCREEN_HEIGHT - totalSize) / 2;
    display.clearDisplay();

    display.fillRect(
        startX, startY,
        totalSize, totalSize,
        SH110X_WHITE
    );

    for(int y = 0; y < qr.size; y++){
        for(int x = 0; x < qr.size; x++){
            if(qrcode_getModule(&qr, x, y)){
                display.fillRect(
                    startX + (x + quietZone) * scale,
                    startY + (y + quietZone) * scale,
                    scale, scale,
                    SH110X_BLACK
                );
            }
        }
    }

    display.display();
    delete []buffer;

    Serial.printf("[QR] Hien thi thanh cong (version=%u, modules=%d, total=%d)\n",
                  version, modules, totalSize);
    return true;
}

// Dong goi du lieu theo dinh dang Tag + Length + Value cua EMVCo.
static String vietqr_tlv(const char *id, const String &value){
    char length[3];
    snprintf(length, sizeof(length), "%02u", static_cast<unsigned>(value.length()));
    return String(id) + length + value;
}

// Tinh CRC16-CCITT de kiem tra tinh toan ven cua payload VietQR.
static uint16_t vietqr_crc16(const String &data){
    uint16_t crc = 0xFFFF;

    for(size_t i = 0; i < data.length(); i++){
        crc ^= static_cast<uint16_t>(static_cast<uint8_t>(data[i])) << 8;

        for(uint8_t bit = 0; bit < 8; bit++){
            crc = (crc & 0x8000) ? (crc << 1) ^ 0x1021 : crc << 1;
        }
    }

    return crc;
}

bool print_vietqr(const char *bankBin,
                  const char *accountNo,
                  const char *amount,
                  const char *addInfo){
    // Kiem tra thong tin bat buoc.
    if(bankBin == nullptr || accountNo == nullptr || amount == nullptr || addInfo == nullptr ||
       bankBin[0] == '\0' || accountNo[0] == '\0'){
        Serial.println("[VIETQR] Loi: thong tin thanh toan khong hop le");
        return false;
    }

    // Dong goi ma ngan hang va so tai khoan thu huong.
    const String accountInfo = vietqr_tlv("00", bankBin) +
                               vietqr_tlv("01", accountNo);

    // Tao thong tin chuyen khoan theo chuan VietQR/NAPAS.
    const String merchantInfo = vietqr_tlv("00", "A000000727") +
                                vietqr_tlv("01", accountInfo) +
                                vietqr_tlv("02", "QRIBFTTA");

    // Ghep cac truong thanh payload VietQR hoan chinh.
    String payload = "000201";

    payload += String(amount).isEmpty() ? "010211" : "010212";

    payload += vietqr_tlv("38", merchantInfo);

    payload += "5303704"; // VND

    if(amount[0] != '\0'){
        payload += vietqr_tlv("54", amount);
    }

    payload += "5802VN";

    if(addInfo[0] != '\0'){
        payload += vietqr_tlv("62", vietqr_tlv("08", addInfo));
    }

    payload += "6304";

    // Tinh CRC va them 4 ky tu hex vao cuoi payload.
    char crcText[5];
    snprintf(crcText, sizeof(crcText), "%04X", vietqr_crc16(payload));
    payload += crcText;

    Serial.printf("[VIETQR] Da tao payload thanh toan %u byte\n", payload.length());

    // Tao ma QR tu payload va hien thi len OLED.
    return print_QR(payload);
}

bool print_QR_from_url(const char *url){
    if(WiFi.status() != WL_CONNECTED){
        Serial.printf("[QR HTTP] Loi: WiFi chua ket noi (status=%d) -> return false\n",
                      WiFi.status());
        return false;
    }

    if (url == nullptr || url[0] == '\0'){
        Serial.println("[QR HTTP] Loi: URL rong -> return false");
        return false;
    }

    Serial.printf("[QR HTTP] GET %s\n", url);

    HTTPClient http;
    WiFiClientSecure client;

    client.setInsecure();

    if(!http.begin(client, url)){
        Serial.println("[QR HTTP] Loi: http.begin that bai -> return false");
        return false;
    }

    http.setTimeout(10000);

    int status = http.GET();
    if(status != HTTP_CODE_OK){
        Serial.printf("[QR HTTP] Loi: HTTP status=%d (%s) -> return false\n",
                      status, http.errorToString(status).c_str());
        http.end();
        return false;
    }

    String contentType = http.header("Content-Type");
    Serial.printf("[QR HTTP] Content-Type: %s, Content-Length: %d\n",
                  contentType.c_str(), http.getSize());
    if(contentType.indexOf("image/") >= 0){
        Serial.println("[QR HTTP] Loi: URL tra ve file anh; ham nay chi tao QR tu payload dang text -> return false");
        http.end();
        return false;
    }

    String payload = http.getString();
    http.end();
    payload.trim();
    if(payload.isEmpty()){
        Serial.println("[QR HTTP] Loi: response body rong -> return false");
        return false;
    }
    Serial.printf("[QR HTTP] Da nhan payload text %u byte\n", payload.length());
    return print_QR(payload);
}

void oled_show(){
    display.display();
}
