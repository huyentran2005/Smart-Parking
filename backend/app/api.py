import hmac
import re
from base64 import b64encode
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from PIL import Image, UnidentifiedImageError
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from . import config, storage, vietqr, workflow
from .auth import operator, owner
from .db import transaction


def require_token(received, expected):
    if not expected or not hmac.compare_digest(received or '', f'Bearer {expected}'):
        raise HTTPException(401, 'Invalid credentials')


def camera(authorization: str | None = Header(None)):
    require_token(authorization, config.CAMERA_TOKEN)


dashboard = APIRouter(prefix='/api/v1', dependencies=[Depends(operator)])
integrations = APIRouter(prefix='/api/v1')


class CardCreate(BaseModel):
    uid: str = Field(min_length=8, max_length=20)
    from_scan: bool = False


class CardUpdate(BaseModel):
    status: Literal['active', 'blocked']


class SessionUpdate(BaseModel):
    license_plate: str | None = Field(default=None, max_length=16)
    slot_id: int | None = Field(default=None, ge=1)


class CaptureReview(BaseModel):
    license_plate: str = Field(min_length=5, max_length=16)


class PaymentConfirmation(BaseModel):
    received: Literal[True]


class GateControl(BaseModel):
    action: Literal['open', 'close']


class ParkingSettings(BaseModel):
    fee_vnd: int = Field(gt=0, le=2_147_483_647, strict=True)
    ir_sensor_count: int = Field(ge=1, le=4, strict=True)


@dashboard.get('/parking/settings', dependencies=[Depends(owner)])
def get_parking_settings():
    with transaction() as conn:
        settings = conn.execute('SELECT fee_vnd, ir_sensor_count FROM parking_settings WHERE id').fetchone()
        return settings or {'fee_vnd': config.PARKING_FEE_VND, 'ir_sensor_count': 4}


@dashboard.put('/parking/settings', dependencies=[Depends(owner)])
def save_parking_settings(body: ParkingSettings):
    with transaction(workflow=True) as conn:
        blocked = conn.execute('''SELECT 1 FROM active_parking_slots sl
            WHERE sl.sensor_channel > %s AND (sl.occupied IS TRUE OR EXISTS (
                SELECT 1 FROM parking_sessions s
                WHERE s.slot_id=sl.id AND s.status NOT IN ('closed', 'cancelled')
            )) LIMIT 1''', (body.ir_sensor_count,)).fetchone()
        if blocked:
            raise HTTPException(409, 'Ô cần tắt vẫn có xe hoặc đang được gán cho lượt gửi chưa kết thúc.')
        return conn.execute('''INSERT INTO parking_settings (fee_vnd, ir_sensor_count) VALUES (%s, %s)
            ON CONFLICT (id) DO UPDATE SET fee_vnd=EXCLUDED.fee_vnd, ir_sensor_count=EXCLUDED.ir_sensor_count
            RETURNING fee_vnd, ir_sensor_count''', (body.fee_vnd, body.ir_sensor_count)).fetchone()


@dashboard.get('/gate/control')
def get_gate_control():
    with transaction() as conn:
        return workflow.gate_control_status(conn, config.GATE_DEVICE_ID)


@dashboard.post('/gate/control')
def control_gate(body: GateControl, account=Depends(operator)):
    try:
        with transaction(workflow=True) as conn:
            command_id = workflow.create_gate_control(conn, config.GATE_DEVICE_ID, body.action, account['id'])
    except workflow.GateControlConflict as error:
        raise HTTPException(409, str(error)) from error
    if command_id is None:
        return {'status': 'already_closed', 'command_id': None}
    return {'status': 'queued', 'command_id': str(command_id)}


@dashboard.get('/parking/summary')
def summary():
    return parking_state()['summary']


@dashboard.get('/parking/slots')
def slots():
    with transaction() as conn:
        return conn.execute('SELECT * FROM active_parking_slots ORDER BY sensor_channel').fetchall()


@dashboard.get('/camera/preview')
def camera_preview():
    from . import camera_upload

    return {'url': camera_upload.preview_url}


@dashboard.get('/camera/frame')
def camera_frame():
    from time import time
    from . import camera_upload

    now = time()
    camera_upload.preview_requested_until = now + 6
    if camera_upload.latest_preview_jpeg and now - camera_upload.latest_preview_at < 5:
        return Response(camera_upload.latest_preview_jpeg, media_type='image/jpeg',
                        headers={'Cache-Control': 'private, no-store'})
    return Response(status_code=204, headers={'Cache-Control': 'private, no-store'})


@dashboard.get('/parking/state')
def parking_state():
    rows = slots()
    occupied = sum(row['occupied'] is True for row in rows)
    available = sum(row['occupied'] is False for row in rows)
    return {'slots': rows, 'summary': {
        'total': len(rows), 'available': available, 'occupied': occupied,
        'unknown': len(rows) - available - occupied,
    }}


SESSION_FIELDS = '''SELECT s.*, c.uid AS card_uid, sl.code AS slot_code,
    p.order_code, p.amount_vnd, p.status AS payment_status, p.paid_at AS payment_paid_at,
    staff.email AS payment_confirmed_by
    FROM parking_sessions s JOIN rfid_cards c ON s.card_id=c.id
    LEFT JOIN parking_slots sl ON s.slot_id=sl.id
    LEFT JOIN LATERAL (SELECT * FROM payments WHERE session_id=s.id ORDER BY id DESC LIMIT 1) p ON true
    LEFT JOIN parking_accounts staff ON p.confirmed_by_account_id=staff.id'''


@dashboard.get('/parking/sessions')
def sessions(uid: str | None = Query(None, max_length=20), plate: str | None = Query(None, max_length=16),
             status: str | None = Query(None, max_length=40), limit: int = Query(25, ge=1, le=100),
             offset: int = Query(0, ge=0)):
    filters, values = [], []
    for expression, value in [('c.uid=%s', uid.upper() if uid else None), ('s.license_plate ILIKE %s',
                               f'%{workflow.plate_key(plate)}%' if plate else None), ('s.status=%s', status)]:
        if value is not None:
            filters.append(expression)
            values.append(value)
    where = ' WHERE ' + ' AND '.join(filters) if filters else ''
    with transaction() as conn:
        return conn.execute(SESSION_FIELDS + where + ' ORDER BY s.created_at DESC, s.id DESC LIMIT %s OFFSET %s',
                            (*values, limit, offset)).fetchall()


@dashboard.get('/parking/sessions/{session_id}')
def get_session(session_id: int):
    with transaction() as conn:
        row = conn.execute(SESSION_FIELDS + ' WHERE s.id=%s', (session_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Session not found')
        return row


@dashboard.get('/parking/sessions/{session_id}/payment-qr/{order_code}')
def get_payment_qr(session_id: int, order_code: str, response: Response):
    with transaction() as conn:
        payment = conn.execute('''SELECT p.*,
            EXTRACT(EPOCH FROM (p.created_at + %s * interval '1 second' - now())) AS seconds_left
            FROM payments p JOIN parking_sessions s ON s.id=p.session_id
            WHERE p.session_id=%s AND p.order_code=%s AND p.status='pending' AND s.status='awaiting_payment'
              AND p.created_at > now() - %s * interval '1 second' ''',
            (config.PAYMENT_TIMEOUT_SECONDS, session_id, order_code, config.PAYMENT_TIMEOUT_SECONDS)).fetchone()
    if not payment:
        raise HTTPException(404, 'Đơn thanh toán không còn hiệu lực.')
    bank_bin, account_no = workflow.payment_recipient(payment)
    try:
        payload = vietqr.payment_payload(bank_bin, account_no, payment['amount_vnd'], payment['order_code'])
    except ValueError:
        raise HTTPException(409, 'Thông tin thanh toán VietQR không hợp lệ.')
    response.headers['Cache-Control'] = 'no-store'
    return {'image': 'data:image/png;base64,' + b64encode(vietqr.qr_png(payload)).decode('ascii'),
            'expires_in_ms': int(payment['seconds_left'] * 1000), 'amount_vnd': payment['amount_vnd'],
            'order_code': payment['order_code'], 'bank_bin': bank_bin, 'account_no': account_no}


@dashboard.patch('/parking/sessions/{session_id}')
def update_session(session_id: int, body: SessionUpdate):
    changes = body.model_dump(exclude_unset=True)
    try:
        with transaction(workflow=True) as conn:
            row = conn.execute('SELECT * FROM parking_sessions WHERE id=%s', (session_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Session not found')
            if row['status'] not in ('in_parking', 'entry_allowed'):
                raise HTTPException(409, 'Session cannot be edited in its current state')
            if 'license_plate' in changes:
                plate = workflow.plate_key(changes['license_plate'])
                if not 5 <= len(plate) <= 12:
                    raise HTTPException(422, 'Invalid plate')
                conn.execute('UPDATE parking_sessions SET license_plate=%s WHERE id=%s', (plate, session_id))
            if 'slot_id' in changes:
                slot = changes['slot_id']
                if slot is not None and not conn.execute('SELECT id FROM active_parking_slots WHERE id=%s', (slot,)).fetchone():
                    raise HTTPException(422, 'Unknown slot')
                conn.execute('UPDATE parking_sessions SET slot_id=%s WHERE id=%s', (slot, session_id))
            return conn.execute(SESSION_FIELDS + ' WHERE s.id=%s', (session_id,)).fetchone()
    except UniqueViolation as error:
        raise HTTPException(409, 'Slot already assigned to an open session') from error


@dashboard.get('/rfid-cards')
def list_cards():
    with transaction() as conn:
        return conn.execute('SELECT * FROM rfid_cards ORDER BY id DESC').fetchall()


@dashboard.get('/rfid-cards/enrollment-queue')
def enrollment_queue():
    with transaction() as conn:
        return conn.execute("""SELECT uid, scanned_at FROM rfid_enrollment_queue
            WHERE scanned_at > now() - interval '10 minutes' ORDER BY scanned_at DESC, uid LIMIT 50""").fetchall()


@dashboard.post('/rfid-cards', status_code=201)
def create_card(body: CardCreate):
    uid = body.uid.strip().upper()
    if not workflow.RFID_UID.fullmatch(uid):
        raise HTTPException(422, 'Invalid RFID UID')
    try:
        with transaction(workflow=True) as conn:
            if body.from_scan:
                scan = conn.execute("""SELECT 1 FROM rfid_enrollment_queue
                    WHERE uid=%s AND scanned_at > now() - interval '10 minutes'""", (uid,)).fetchone()
                if not scan:
                    raise HTTPException(409, 'Lượt quẹt đã hết hạn hoặc thẻ đã được tạo. Vui lòng kiểm tra và quẹt lại nếu cần.')
            card = conn.execute('INSERT INTO rfid_cards (uid) VALUES (%s) RETURNING *', (uid,)).fetchone()
            conn.execute('DELETE FROM rfid_enrollment_queue WHERE uid=%s', (uid,))
            return card
    except UniqueViolation as error:
        raise HTTPException(409, 'UID already registered') from error


@dashboard.patch('/rfid-cards/{card_id}')
def update_card(card_id: int, body: CardUpdate):
    with transaction(workflow=True) as conn:
        row = conn.execute('UPDATE rfid_cards SET status=%s WHERE id=%s RETURNING *', (body.status, card_id)).fetchone()
        if not row:
            raise HTTPException(404, 'Card not found')
        return row


@dashboard.post('/parking/sessions/{session_id}/payments/{order_code}/confirm')
def confirm_payment(session_id: int, order_code: str, body: PaymentConfirmation, account=Depends(operator)):
    with transaction(workflow=True) as conn:
        if workflow.gate_control_in_progress(conn, config.GATE_DEVICE_ID):
            raise HTTPException(409, 'Barie đang được điều khiển thủ công. Hãy đợi thao tác đó hoàn tất.')
        if not workflow.confirm_manual_payment(conn, session_id, order_code, account['id']):
            raise HTTPException(409, 'Đơn này không còn chờ xác nhận hoặc đã hết hạn.')
    return {'status': 'paid'}


async def read_body(request, maximum):
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > maximum:
            raise HTTPException(413, 'Request too large')
        content.extend(chunk)
    return bytes(content)


@integrations.put('/captures/{capture_id}/image', dependencies=[Depends(camera)])
async def upload_image(capture_id: UUID, request: Request):
    if request.headers.get('content-type', '').split(';')[0] != 'image/jpeg':
        raise HTTPException(415, 'Send image/jpeg')
    data = await read_body(request, 2_000_000)
    return await run_in_threadpool(save_capture, capture_id, data)


def save_capture(capture_id, data):
    with transaction() as conn:
        capture = conn.execute('SELECT * FROM plate_captures WHERE id=%s', (capture_id,)).fetchone()
    if not capture or capture['camera_id'] != config.CAMERA_ID:
        raise HTTPException(404, 'Unknown capture')
    if capture['status'] != 'pending':
        return capture
    try:
        plate, confidence = storage.recognize_plate(data)
    except (UnidentifiedImageError, ValueError, OSError, Image.DecompressionBombError) as error:
        raise HTTPException(422, 'Invalid JPEG') from error
    with transaction(workflow=True) as conn:
        capture = conn.execute('SELECT * FROM plate_captures WHERE id=%s', (capture_id,)).fetchone()
        if capture['status'] != 'pending':
            return capture
        key = f"sessions/{capture['session_id']}/{capture['direction']}/{capture_id}.jpg"
        storage.store_jpeg(key, data)
        session = conn.execute('SELECT license_plate FROM parking_sessions WHERE id=%s', (capture['session_id'],)).fetchone()
        accepted = bool(plate and confidence is not None and confidence >= config.OCR_MIN_CONFIDENCE
                        and (capture['direction'] == 'entry' or workflow.plate_key(session['license_plate']) == plate))
        capture = conn.execute('''UPDATE plate_captures SET object_key=%s,captured_at=now(),ocr_plate=%s,
            ocr_confidence=%s, confirmed_plate=%s,status=%s WHERE id=%s RETURNING *''',
            (key, plate, confidence, plate if accepted else None, 'accepted' if accepted else 'needs_review', capture_id)).fetchone()
        workflow.capture_result(conn, capture, plate, accepted)
        return capture


@dashboard.get('/parking/sessions/{session_id}/captures')
def list_captures(session_id: int):
    with transaction() as conn:
        return conn.execute('SELECT * FROM plate_captures WHERE session_id=%s ORDER BY created_at DESC', (session_id,)).fetchall()


@dashboard.post('/parking/sessions/{session_id}/captures/retry', status_code=202)
def retry_capture(session_id: int):
    with transaction(workflow=True) as conn:
        session = conn.execute('SELECT * FROM parking_sessions WHERE id=%s', (session_id,)).fetchone()
        if not session or session['status'] not in ('awaiting_entry_capture', 'awaiting_entry_review',
                                                     'awaiting_exit_capture', 'awaiting_exit_review'):
            raise HTTPException(409, 'Session is not waiting for a capture')
        direction = session['status'].split('_')[1]
        conn.execute("DELETE FROM plate_captures WHERE session_id=%s AND direction=%s AND status IN ('pending','needs_review','failed')",
                     (session_id, direction))
        workflow.request_capture(conn, session, direction, notify_gate=False)
    return {'queued': True}


@dashboard.get('/captures/{capture_id}/image')
def view_image(capture_id: UUID):
    with transaction() as conn:
        row = conn.execute('SELECT object_key FROM plate_captures WHERE id=%s', (capture_id,)).fetchone()
    if not row or not row['object_key']:
        raise HTTPException(404, 'Image not found')
    return Response(storage.read_jpeg(row['object_key']), media_type='image/jpeg', headers={'Cache-Control': 'private, no-store'})


@dashboard.post('/captures/{capture_id}/review')
def review_capture(capture_id: UUID, body: CaptureReview):
    plate = workflow.plate_key(body.license_plate)
    if not 5 <= len(plate) <= 12:
        raise HTTPException(422, 'Invalid plate')
    with transaction(workflow=True) as conn:
        capture = conn.execute('SELECT * FROM plate_captures WHERE id=%s', (capture_id,)).fetchone()
        if not capture or capture['status'] != 'needs_review':
            raise HTTPException(409, 'Capture is not waiting for review')
        if capture['direction'] == 'exit':
            session = conn.execute('SELECT license_plate FROM parking_sessions WHERE id=%s', (capture['session_id'],)).fetchone()
            if workflow.plate_key(session['license_plate']) != plate:
                raise HTTPException(409, 'Exit plate does not match the entry plate')
        capture = conn.execute("UPDATE plate_captures SET confirmed_plate=%s,status='accepted' WHERE id=%s RETURNING *",
                               (plate, capture_id)).fetchone()
        workflow.capture_result(conn, capture, plate, True)
        return capture
