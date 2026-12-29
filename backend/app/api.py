import hashlib
import hmac
import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from PIL import Image, UnidentifiedImageError
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, ValidationError

from . import config, storage, workflow
from .db import transaction


def require_token(received, expected):
    if not expected or not hmac.compare_digest(received or '', f'Bearer {expected}'):
        raise HTTPException(401, 'Invalid credentials')


def admin(authorization: str | None = Header(None)):
    require_token(authorization, config.ADMIN_TOKEN)


def camera(authorization: str | None = Header(None)):
    require_token(authorization, config.CAMERA_TOKEN)


dashboard = APIRouter(prefix='/api/v1', dependencies=[Depends(admin)])
integrations = APIRouter(prefix='/api/v1')


class CardCreate(BaseModel):
    uid: str = Field(min_length=8, max_length=20)


class CardUpdate(BaseModel):
    status: Literal['active', 'blocked']


class SessionUpdate(BaseModel):
    license_plate: str | None = Field(default=None, max_length=16)
    slot_id: int | None = Field(default=None, ge=1)


class CaptureReview(BaseModel):
    license_plate: str = Field(min_length=5, max_length=16)


class PaymentNotice(BaseModel):
    order_code: str = Field(min_length=1, max_length=40)
    transaction_id: str = Field(min_length=1, max_length=100)
    amount_vnd: int = Field(gt=0, strict=True)
    status: Literal['paid']


@dashboard.get('/parking/summary')
def summary():
    with transaction() as conn:
        return conn.execute('''SELECT count(*) AS total, count(*) FILTER (WHERE occupied=false) AS available,
            count(*) FILTER (WHERE occupied=true) AS occupied, count(*) FILTER (WHERE occupied IS NULL) AS unknown
            FROM parking_slots''').fetchone()


@dashboard.get('/parking/slots')
def slots():
    with transaction() as conn:
        return conn.execute('SELECT * FROM parking_slots ORDER BY sensor_channel').fetchall()


SESSION_FIELDS = '''SELECT s.*, c.uid AS card_uid, sl.code AS slot_code,
    p.order_code, p.amount_vnd, p.status AS payment_status
    FROM parking_sessions s JOIN rfid_cards c ON s.card_id=c.id
    LEFT JOIN parking_slots sl ON s.slot_id=sl.id
    LEFT JOIN LATERAL (SELECT * FROM payments WHERE session_id=s.id ORDER BY id DESC LIMIT 1) p ON true'''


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
                if slot is not None and not conn.execute('SELECT id FROM parking_slots WHERE id=%s', (slot,)).fetchone():
                    raise HTTPException(422, 'Unknown slot')
                conn.execute('UPDATE parking_sessions SET slot_id=%s WHERE id=%s', (slot, session_id))
            return conn.execute(SESSION_FIELDS + ' WHERE s.id=%s', (session_id,)).fetchone()
    except UniqueViolation as error:
        raise HTTPException(409, 'Slot already assigned to an open session') from error


@dashboard.get('/rfid-cards')
def list_cards():
    with transaction() as conn:
        return conn.execute('SELECT * FROM rfid_cards ORDER BY id DESC').fetchall()


@dashboard.post('/rfid-cards', status_code=201)
def create_card(body: CardCreate):
    uid = body.uid.strip().upper()
    if not re.fullmatch(r'(?:[0-9A-F]{8}|[0-9A-F]{14}|[0-9A-F]{20})', uid):
        raise HTTPException(422, 'Invalid RFID UID')
    try:
        with transaction() as conn:
            return conn.execute('INSERT INTO rfid_cards (uid) VALUES (%s) RETURNING *', (uid,)).fetchone()
    except UniqueViolation as error:
        raise HTTPException(409, 'UID already registered') from error


@dashboard.patch('/rfid-cards/{card_id}')
def update_card(card_id: int, body: CardUpdate):
    with transaction(workflow=True) as conn:
        row = conn.execute('UPDATE rfid_cards SET status=%s WHERE id=%s RETURNING *', (body.status, card_id)).fetchone()
        if not row:
            raise HTTPException(404, 'Card not found')
        return row


@integrations.post('/payments/webhooks/{provider}')
async def payment_webhook(provider: Literal['signed'], request: Request, x_payment_signature: str = Header('')):
    raw = await read_body(request, 16_384)
    secret = config.PAYMENT_WEBHOOK_SECRET
    if not secret:
        raise HTTPException(503, 'Payment webhook is not configured')
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(x_payment_signature, expected):
        raise HTTPException(401, 'Invalid payment signature')
    try:
        notice = PaymentNotice.model_validate_json(raw)
    except ValidationError as error:
        raise HTTPException(422, 'Invalid payment event') from error

    def save_payment():
        with transaction(workflow=True) as conn:
            return workflow.confirm_payment(conn, notice.order_code, notice.transaction_id, notice.amount_vnd)

    try:
        confirmed = await run_in_threadpool(save_payment)
    except UniqueViolation as error:
        raise HTTPException(409, 'Transaction already assigned to another order') from error
    if not confirmed:
        raise HTTPException(409, 'Payment does not match a pending order')
    return {'accepted': True}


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
        conn.execute("UPDATE plate_captures SET status='failed' WHERE session_id=%s AND direction=%s AND status IN ('pending','needs_review')",
                     (session_id, direction))
        workflow.request_capture(conn, session, direction)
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
