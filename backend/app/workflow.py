import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from psycopg.types.json import Jsonb

from . import config


def plate_key(value: str | None) -> str:
    return re.sub(r'[^A-Z0-9]', '', (value or '').upper())


def enqueue(conn, device_id, action, payload):
    command_id = uuid4()
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=45)
    message = {**payload, 'command_id': str(command_id), 'expires_at': int(expires_at.timestamp())}
    conn.execute('INSERT INTO mqtt_outbox (id, topic, payload, expires_at) VALUES (%s, %s, %s, %s)',
                 (command_id, f'smart-parking/{device_id}/commands/{action}', Jsonb(message), expires_at))
    return command_id


def gate_allowed(conn, session, direction):
    command = enqueue(conn, session['gate_device_id'], f'{direction}-approved', {'session_id': session['id']})
    conn.execute('UPDATE parking_sessions SET status=%s, passage_command_id=%s WHERE id=%s',
                 (f'{direction}_allowed', command, session['id']))


def request_capture(conn, session, direction):
    capture_id = uuid4()
    conn.execute('INSERT INTO plate_captures (id, session_id, direction, camera_id) VALUES (%s, %s, %s, %s)',
                 (capture_id, session['id'], direction, config.CAMERA_ID))
    conn.execute('UPDATE parking_sessions SET status=%s WHERE id=%s', (f'awaiting_{direction}_capture', session['id']))
    enqueue(conn, config.CAMERA_ID, 'capture', {
        'capture_id': str(capture_id), 'session_id': session['id'], 'direction': direction,
    })
    enqueue(conn, session['gate_device_id'], 'notice',
            {'text': 'Card accepted; checking plate', 'audio': '/card_success.mp3'})


def show_payment(conn, session):
    payment = conn.execute("SELECT * FROM payments WHERE session_id=%s AND status IN ('pending','paid')",
                           (session['id'],)).fetchone()
    if payment and payment['status'] == 'paid':
        gate_allowed(conn, session, 'exit')
        return
    if not config.VIETQR_BANK_BIN or not config.VIETQR_ACCOUNT_NO:
        conn.execute("UPDATE parking_sessions SET status='in_parking' WHERE id=%s", (session['id'],))
        enqueue(conn, session['gate_device_id'], 'notice',
                {'text': 'QR not configured', 'audio': '/payment_failed.mp3'})
        return
    if not payment:
        payment = conn.execute('INSERT INTO payments (session_id, order_code, amount_vnd) VALUES (%s,%s,%s) RETURNING *',
                               (session['id'], 'SP' + uuid4().hex[:16].upper(), config.PARKING_FEE_VND)).fetchone()
    conn.execute("UPDATE parking_sessions SET status='awaiting_payment' WHERE id=%s", (session['id'],))
    enqueue(conn, session['gate_device_id'], 'show-payment', {
        'session_id': session['id'], 'order_code': payment['order_code'], 'amount_vnd': payment['amount_vnd'],
        'bank_bin': config.VIETQR_BANK_BIN, 'account_no': config.VIETQR_ACCOUNT_NO,
    })


def card_scan(conn, device, uid):
    card = conn.execute('SELECT * FROM rfid_cards WHERE uid=%s', (uid.upper(),)).fetchone()
    if not card or card['status'] != 'active':
        enqueue(conn, device, 'notice', {'text': 'Invalid card', 'audio': '/card_error.mp3'})
        return
    session = conn.execute("SELECT * FROM parking_sessions WHERE card_id=%s AND status NOT IN ('closed','cancelled')",
                           (card['id'],)).fetchone()
    busy = conn.execute("""SELECT id FROM parking_sessions WHERE gate_device_id=%s AND status IN
        ('awaiting_entry_capture','awaiting_entry_review','entry_allowed','awaiting_exit_capture',
        'awaiting_exit_review','awaiting_payment','exit_allowed')""", (device,)).fetchone()
    if busy:
        if session and busy['id'] == session['id'] and session['status'] == 'awaiting_payment':
            show_payment(conn, session)
        return
    if session:
        if session['status'] != 'in_parking':
            return
        session = conn.execute('UPDATE parking_sessions SET gate_device_id=%s WHERE id=%s RETURNING *',
                               (device, session['id'])).fetchone()
        if config.CAMERA_ENABLED:
            request_capture(conn, session, 'exit')
        else:
            show_payment(conn, session)
        return
    free = conn.execute("SELECT 1 FROM parking_slots WHERE occupied=false AND updated_at > now() - interval '2 minutes' LIMIT 1").fetchone()
    if not free:
        enqueue(conn, device, 'notice', {'text': 'No known free slot', 'audio': '/full.mp3'})
        return
    session = conn.execute("""INSERT INTO parking_sessions (card_id,gate_device_id,status)
        VALUES (%s,%s,'entry_allowed') RETURNING *""", (card['id'], device)).fetchone()
    if config.CAMERA_ENABLED:
        request_capture(conn, session, 'entry')
    else:
        gate_allowed(conn, session, 'entry')


def gate_result(conn, device, event, data):
    session = conn.execute('SELECT * FROM parking_sessions WHERE id=%s AND gate_device_id=%s',
                           (data['session_id'], device)).fetchone()
    if not session or str(session['passage_command_id']) != data['command_id']:
        return
    direction = data['direction']
    if direction not in ('entry', 'exit') or session['status'] != f'{direction}_allowed':
        return
    if event == 'vehicle-passed':
        if direction == 'entry':
            conn.execute("UPDATE parking_sessions SET status='in_parking', entered_at=now() WHERE id=%s", (session['id'],))
        else:
            conn.execute("UPDATE parking_sessions SET status='closed', exited_at=now() WHERE id=%s", (session['id'],))
    else:
        conn.execute('UPDATE parking_sessions SET status=%s WHERE id=%s',
                     ('cancelled' if direction == 'entry' else 'in_parking', session['id']))


def capture_result(conn, capture, plate, accepted):
    session = conn.execute('SELECT * FROM parking_sessions WHERE id=%s', (capture['session_id'],)).fetchone()
    direction = capture['direction']
    if session['status'] not in (f'awaiting_{direction}_capture', f'awaiting_{direction}_review'):
        return
    if not accepted or (direction == 'exit' and plate_key(session['license_plate']) != plate_key(plate)):
        conn.execute('UPDATE parking_sessions SET status=%s WHERE id=%s', (f'awaiting_{direction}_review', session['id']))
        enqueue(conn, session['gate_device_id'], 'notice',
                {'text': 'Plate requires review', 'audio': '/warning.mp3'})
        return
    if direction == 'entry':
        conn.execute('UPDATE parking_sessions SET license_plate=%s WHERE id=%s', (plate, session['id']))
        gate_allowed(conn, session, 'entry')
    else:
        show_payment(conn, session)


def confirm_payment(conn, order_code, transaction_id, amount):
    payment = conn.execute('SELECT * FROM payments WHERE order_code=%s', (order_code,)).fetchone()
    if not payment or payment['amount_vnd'] != amount:
        return False
    if payment['status'] == 'paid':
        return payment['provider_txn_id'] == transaction_id
    session = conn.execute('SELECT * FROM parking_sessions WHERE id=%s', (payment['session_id'],)).fetchone()
    if payment['status'] != 'pending' or session['status'] != 'awaiting_payment':
        return False
    conn.execute("UPDATE payments SET status='paid', paid_at=now(), provider_txn_id=%s WHERE id=%s",
                 (transaction_id, payment['id']))
    gate_allowed(conn, session, 'exit')
    return True


def expire_payments(conn):
    rows = conn.execute('''SELECT p.id,s.id AS session_id,s.gate_device_id FROM payments p
        JOIN parking_sessions s ON s.id=p.session_id
        WHERE p.status='pending' AND s.status='awaiting_payment'
        AND p.created_at < now() - (%s * interval '1 second')''',
        (config.PAYMENT_TIMEOUT_SECONDS,)).fetchall()
    for row in rows:
        conn.execute("UPDATE payments SET status='expired' WHERE id=%s", (row['id'],))
        conn.execute("UPDATE parking_sessions SET status='in_parking' WHERE id=%s", (row['session_id'],))
        enqueue(conn, row['gate_device_id'], 'payment-expired',
                {'session_id': row['session_id']})
