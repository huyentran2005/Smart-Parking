import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from psycopg.types.json import Jsonb

from . import config, vietqr

RFID_UID = re.compile(r'(?:[0-9A-F]{8}|[0-9A-F]{14}|[0-9A-F]{20})')


class GateControlConflict(Exception):
    pass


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


def request_capture(conn, session, direction, notify_gate=True, trigger_camera=True):
    capture_id = uuid4()
    conn.execute('INSERT INTO plate_captures (id, session_id, direction, camera_id) VALUES (%s, %s, %s, %s)',
                 (capture_id, session['id'], direction, config.CAMERA_ID))
    conn.execute('UPDATE parking_sessions SET status=%s WHERE id=%s', (f'awaiting_{direction}_capture', session['id']))
    if trigger_camera:
        enqueue(conn, config.CAMERA_ID, 'capture', {
            'capture_id': str(capture_id), 'session_id': session['id'], 'direction': direction,
        })
    if notify_gate:
        enqueue(conn, session['gate_device_id'], 'notice',
                {'text': 'Card accepted; checking plate', 'audio': '/card_success.mp3'})


def payment_recipient(payment):
    if payment and payment.get('bank_bin') and payment.get('account_no'):
        return payment['bank_bin'], payment['account_no']
    return config.VIETQR_BANK_BIN, config.VIETQR_ACCOUNT_NO


def show_payment(conn, session):
    payment = conn.execute("SELECT * FROM payments WHERE session_id=%s AND status IN ('pending','paid')",
                           (session['id'],)).fetchone()
    if payment and payment['status'] == 'paid':
        gate_allowed(conn, session, 'exit')
        return
    bank_bin, account_no = payment_recipient(payment)
    if not vietqr.valid_recipient(bank_bin, account_no):
        conn.execute("UPDATE parking_sessions SET status='in_parking' WHERE id=%s", (session['id'],))
        enqueue(conn, session['gate_device_id'], 'notice',
                {'text': 'QR not configured', 'audio': '/payment_failed.mp3'})
        return
    if not payment:
        settings = conn.execute('SELECT fee_vnd FROM parking_settings WHERE id').fetchone()
        fee_vnd = settings['fee_vnd'] if settings else config.PARKING_FEE_VND
        payment = conn.execute('''INSERT INTO payments (session_id, order_code, amount_vnd, bank_bin, account_no)
            VALUES (%s,%s,%s,%s,%s) RETURNING *''',
            (session['id'], 'SP' + uuid4().hex[:16].upper(), fee_vnd, bank_bin, account_no)).fetchone()
    elif not payment.get('bank_bin'):
        conn.execute('UPDATE payments SET bank_bin=%s, account_no=%s WHERE id=%s', (bank_bin, account_no, payment['id']))
    conn.execute("UPDATE parking_sessions SET status='awaiting_payment' WHERE id=%s", (session['id'],))
    enqueue(conn, session['gate_device_id'], 'show-payment', {
        'session_id': session['id'], 'order_code': payment['order_code'], 'amount_vnd': payment['amount_vnd'],
        'bank_bin': bank_bin, 'account_no': account_no,
    })


def expire_gate_controls(conn, device):
    conn.execute("""UPDATE gate_control_commands SET status='expired', updated_at=now(), result='no_device_ack'
        WHERE gate_device_id=%s AND status IN ('queued','published') AND expires_at<=now()""", (device,))


def gate_control_in_progress(conn, device):
    expire_gate_controls(conn, device)
    pending = conn.execute("""SELECT 1 FROM gate_control_commands WHERE gate_device_id=%s
        AND status IN ('queued','published') LIMIT 1""", (device,)).fetchone()
    state = conn.execute('SELECT state FROM gate_control_state WHERE gate_device_id=%s', (device,)).fetchone()
    return bool(pending or (state and state['state'] == 'open'))


def create_gate_control(conn, device, action, account_id):
    expire_gate_controls(conn, device)
    pending = conn.execute("""SELECT id, action FROM gate_control_commands WHERE gate_device_id=%s
        AND status IN ('queued','published') FOR UPDATE""", (device,)).fetchone()
    if pending:
        raise GateControlConflict('Đang có một lệnh barie chờ ESP32 phản hồi. Vui lòng đợi.')

    active_passage = conn.execute("""SELECT status FROM parking_sessions WHERE gate_device_id=%s AND status IN
        ('awaiting_entry_capture','awaiting_entry_review','entry_allowed','awaiting_exit_capture',
         'awaiting_exit_review','awaiting_payment','exit_allowed') LIMIT 1""", (device,)).fetchone()
    if active_passage and (action != 'close' or active_passage['status'] not in ('entry_allowed', 'exit_allowed')):
        raise GateControlConflict('Cổng đang xử lý một lượt xe. Hãy đợi lượt đó hoàn tất.')

    conn.execute("""INSERT INTO gate_control_state (gate_device_id) VALUES (%s)
        ON CONFLICT (gate_device_id) DO NOTHING""", (device,))
    state = conn.execute('SELECT state FROM gate_control_state WHERE gate_device_id=%s FOR UPDATE', (device,)).fetchone()
    if action == 'open' and state['state'] == 'open':
        raise GateControlConflict('Barie đã mở.')
    if action == 'close' and state['state'] == 'closed' and not active_passage:
        return None

    command_id = uuid4()
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=45)
    mqtt_action = f'manual-{action}'
    payload = {'command_id': str(command_id), 'expires_at': int(expires_at.timestamp())}
    conn.execute('INSERT INTO mqtt_outbox (id, topic, payload, expires_at) VALUES (%s,%s,%s,%s)',
                 (command_id, f'smart-parking/{device}/commands/{mqtt_action}', Jsonb(payload), expires_at))
    conn.execute('''INSERT INTO gate_control_commands
        (id, gate_device_id, action, status, requested_by_account_id, expires_at)
        VALUES (%s,%s,%s,'queued',%s,%s)''', (command_id, device, mqtt_action, account_id, expires_at))
    return command_id


def gate_control_status(conn, device):
    expire_gate_controls(conn, device)
    conn.execute("""INSERT INTO gate_control_state (gate_device_id) VALUES (%s)
        ON CONFLICT (gate_device_id) DO NOTHING""", (device,))
    pending = conn.execute("""SELECT action, status, result, created_at, expires_at FROM gate_control_commands
        WHERE gate_device_id=%s AND status IN ('queued','published') ORDER BY created_at DESC LIMIT 1""",
        (device,)).fetchone()
    state = conn.execute('SELECT state, updated_at FROM gate_control_state WHERE gate_device_id=%s',
                         (device,)).fetchone()
    recent = conn.execute("""SELECT action, status, result, created_at, updated_at FROM gate_control_commands
        WHERE gate_device_id=%s ORDER BY created_at DESC LIMIT 1""", (device,)).fetchone()
    passage = conn.execute("""SELECT status FROM parking_sessions WHERE gate_device_id=%s AND status IN
        ('awaiting_entry_capture','awaiting_entry_review','entry_allowed','awaiting_exit_capture',
         'awaiting_exit_review','awaiting_payment','exit_allowed') LIMIT 1""", (device,)).fetchone()
    return {'pending': pending, 'gate_state': state['state'], 'state_updated_at': state['updated_at'],
            'passage_active': bool(passage), 'passage_status': passage['status'] if passage else None,
            'recent': recent}


def gate_control_result(conn, device, data):
    row = conn.execute('''SELECT * FROM gate_control_commands WHERE id=%s AND gate_device_id=%s FOR UPDATE''',
                       (data['command_id'], device)).fetchone()
    if not row:
        return
    result = data['result']
    success = ((row['action'] == 'manual-open' and result == 'opened') or
               (row['action'] == 'manual-close' and result in ('closed', 'already_closed')))
    if row['status'] not in ('queued', 'published'):
        if row['action'] != 'manual-open' or row['result'] != 'opened' or result != 'auto_closed':
            return
    status = 'completed' if success or result == 'auto_closed' else 'rejected'
    conn.execute('UPDATE gate_control_commands SET status=%s, result=%s, updated_at=now() WHERE id=%s',
                 (status, result, row['id']))
    if result in ('opened',):
        next_state = 'open'
    elif result in ('closed', 'already_closed', 'auto_closed'):
        next_state = 'closed'
    else:
        return
    conn.execute('''INSERT INTO gate_control_state (gate_device_id, state, last_command_id, updated_at)
        VALUES (%s,%s,%s,now()) ON CONFLICT (gate_device_id) DO UPDATE
        SET state=EXCLUDED.state,last_command_id=EXCLUDED.last_command_id,updated_at=now()''',
        (device, next_state, row['id']))


def card_scan(conn, device, uid, occurred_at=None):
    uid = uid.upper()
    card = conn.execute('SELECT * FROM rfid_cards WHERE uid=%s', (uid,)).fetchone()
    if not card or card['status'] != 'active':
        if not card and occurred_at is not None and RFID_UID.fullmatch(uid):
            conn.execute("DELETE FROM rfid_enrollment_queue WHERE scanned_at <= now() - interval '10 minutes'")
            conn.execute('''INSERT INTO rfid_enrollment_queue (uid, scanned_at) VALUES (%s, to_timestamp(%s))
                ON CONFLICT (uid) DO UPDATE SET scanned_at=EXCLUDED.scanned_at
                WHERE rfid_enrollment_queue.scanned_at < EXCLUDED.scanned_at''', (uid, occurred_at))
        enqueue(conn, device, 'notice', {'text': 'Invalid card', 'audio': '/card_error.mp3'})
        return
    if gate_control_in_progress(conn, device):
        enqueue(conn, device, 'notice', {'text': 'Gate is under manual control', 'audio': '/warning.mp3'})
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
            request_capture(conn, session, 'exit', trigger_camera=False)
        else:
            show_payment(conn, session)
        return
    free = conn.execute("SELECT 1 FROM active_parking_slots WHERE occupied=false LIMIT 1").fetchone()
    if not free:
        enqueue(conn, device, 'notice', {'text': 'No known free slot', 'audio': '/full.mp3'})
        return
    session = conn.execute("""INSERT INTO parking_sessions (card_id,gate_device_id,status)
        VALUES (%s,%s,'entry_allowed') RETURNING *""", (card['id'], device)).fetchone()
    if config.CAMERA_ENABLED:
        request_capture(conn, session, 'entry', trigger_camera=False)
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
            slot_id = None
            channel = data.get('sensor_channel')
            if isinstance(channel, int) and 1 <= channel <= 4:
                slot = conn.execute('''SELECT sl.id FROM active_parking_slots sl
                    WHERE sl.sensor_channel=%s AND NOT EXISTS (
                        SELECT 1 FROM parking_sessions s
                        WHERE s.slot_id=sl.id AND s.status NOT IN ('closed','cancelled') AND s.id<>%s
                    )''', (channel, session['id'])).fetchone()
                if slot:
                    slot_id = slot['id']
            conn.execute('''UPDATE parking_sessions
                SET status='in_parking', entered_at=now(), slot_id=COALESCE(slot_id, %s)
                WHERE id=%s''', (slot_id, session['id']))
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


def confirm_manual_payment(conn, session_id, order_code, account_id):
    payment = conn.execute('''SELECT p.*, p.created_at > now() - %s * interval '1 second' AS within_timeout
        FROM payments p WHERE p.session_id=%s AND p.order_code=%s''',
        (config.PAYMENT_TIMEOUT_SECONDS, session_id, order_code)).fetchone()
    if not payment:
        return False
    if payment['status'] == 'paid':
        return True
    if payment['status'] != 'pending' or not payment['within_timeout']:
        return False
    session = conn.execute('SELECT * FROM parking_sessions WHERE id=%s', (session_id,)).fetchone()
    if session['status'] != 'awaiting_payment':
        return False
    conn.execute("UPDATE payments SET status='paid', paid_at=now(), confirmed_by_account_id=%s WHERE id=%s",
                 (account_id, payment['id']))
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
