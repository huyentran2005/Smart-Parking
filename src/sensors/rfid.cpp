#include "rfid.h"
#include "config.h"

#include <SPI.h>
#include <MFRC522.h>


MFRC522 rfid(RFID_SS_PIN, RFID_RST_PIN);

bool rfidEnabled = false;

void rfid_init(){
    SPI.begin(
        RFID_SCK_PIN,
        RFID_MISO_PIN,
        RFID_MOSI_PIN,
        RFID_SS_PIN
    );

    rfid.PCD_Init();
    delay(50);
    rfid.PCD_DumpVersionToSerial();
    rfid.PCD_SetAntennaGain(MFRC522::RxGain_max);

    rfid.PCD_AntennaOff();
    rfidEnabled = false;

    Serial.println("RFID initialized");
}

void rfid_disable(){
    if(!rfidEnabled) return ;

    rfid.PCD_AntennaOff();
    rfidEnabled = false;

    Serial.println("RFID antenna OFF");
}

void rfid_enable(){
    if(rfidEnabled) return;

    rfid.PCD_AntennaOn();
    rfidEnabled = true;

    const byte txControl = rfid.PCD_ReadRegister(MFRC522::TxControlReg);
    Serial.printf("[RFID] TxControlReg=0x%02X\n", txControl);
}

bool rfid_readCard(String &uid){
    if(!rfidEnabled) return false;

    byte atqa[2];
    byte atqaSize = sizeof(atqa);
    if (rfid.PICC_RequestA(atqa, &atqaSize) != MFRC522::STATUS_OK) {
        return false;
    }

    const MFRC522::StatusCode status = rfid.PICC_Select(&rfid.uid);
    if(status != MFRC522::STATUS_OK){
        Serial.print("[RFID] ATQA received, UID selection failed: ");
        Serial.println(rfid.GetStatusCodeName(status));
        return false;
    }

    uid = "";

    for(int i = 0; i < rfid.uid.size; i++){
        if(rfid.uid.uidByte[i] < 0x10){
            uid +="0";
        }
        uid += String(rfid.uid.uidByte[i],HEX);
    }

    uid.toUpperCase();

    rfid.PICC_HaltA();
    rfid.PCD_StopCrypto1();

    const MFRC522::PICC_Type type = rfid.PICC_GetType(rfid.uid.sak);
    Serial.printf("[RFID] UID: %s (%u bytes), SAK: 0x%02X, type: ",
                  uid.c_str(), rfid.uid.size, rfid.uid.sak);
    Serial.println(rfid.PICC_GetTypeName(type));
    return true;
}
