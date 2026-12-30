import re
from binascii import crc_hqx
from io import BytesIO

def valid_recipient(bank_bin: str, account_no: str) -> bool:
    return bool(re.fullmatch(r'[0-9]{6}', bank_bin) and re.fullmatch(r'[0-9]{1,19}', account_no))


def field(tag: str, value: str) -> str:
    return f'{tag}{len(value):02d}{value}'


def payment_payload(bank_bin: str, account_no: str, amount_vnd: int, order_code: str) -> str:
    if (not valid_recipient(bank_bin, account_no) or amount_vnd <= 0
            or not re.fullmatch(r'[A-Z0-9]{1,25}', order_code)):
        raise ValueError('Invalid VietQR payment data')
    beneficiary = field('00', bank_bin) + field('01', account_no)
    merchant = field('00', 'A000000727') + field('01', beneficiary) + field('02', 'QRIBFTTA')
    payload = ('000201010212' + field('38', merchant) + '5303704' + field('54', str(amount_vnd))
               + '5802VN' + field('62', field('08', order_code)) + '6304')
    return payload + f'{crc_hqx(payload.encode("ascii"), 0xFFFF):04X}'


def qr_png(payload: str) -> bytes:
    import qrcode

    buffer = BytesIO()
    qrcode.make(payload, box_size=6, border=4).save(buffer, format='PNG')
    return buffer.getvalue()
