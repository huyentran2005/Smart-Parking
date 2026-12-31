import hmac
import logging
from struct import Struct
from time import monotonic
from uuid import UUID

from fastapi import HTTPException

from . import config
from .api import save_capture
from .db import transaction

log = logging.getLogger(__name__)
HEADER = Struct('!36s8sII')
CHUNK_SIZE = 8192
MAX_IMAGE_SIZE = 2_000_000
SIGNATURE_SIZE = 32
preview_url = ''
latest_preview_jpeg = b''
latest_preview_at = 0.0
preview_requested_until = 0.0


def save_chunk(payload):
    if not HEADER.size + SIGNATURE_SIZE < len(payload) <= HEADER.size + CHUNK_SIZE + SIGNATURE_SIZE:
        raise ValueError('Invalid camera packet size')
    signed, signature = payload[:-SIGNATURE_SIZE], payload[-SIGNATURE_SIZE:]
    token = config.CAMERA_TOKEN
    if not token or not hmac.compare_digest(hmac.digest(token.encode(), signed, 'sha256'), signature):
        raise ValueError('Invalid camera packet signature')
    raw_capture, transfer, image_size, index = HEADER.unpack_from(signed)
    capture_id = UUID(raw_capture.decode('ascii'))
    part = signed[HEADER.size:]
    remaining = image_size - index * CHUNK_SIZE
    if not 0 < image_size <= MAX_IMAGE_SIZE or not remaining > 0 or len(part) != min(CHUNK_SIZE, remaining):
        raise ValueError('Invalid camera chunk')

    with transaction() as conn:
        conn.execute('''INSERT INTO camera_image_chunks (capture_id, transfer_id, image_size, part_index, jpeg_part)
            SELECT id, %s, %s, %s, %s FROM plate_captures
            WHERE id=%s AND camera_id=%s AND status='pending' AND created_at > now() - interval '5 minutes'
            ON CONFLICT DO NOTHING''', (transfer, image_size, index, part, capture_id, config.CAMERA_ID))


def process_uploads(stop):
    last_cleanup = float('-inf')
    while not stop.is_set():
        try:
            with transaction() as conn:
                if monotonic() - last_cleanup >= 30:
                    conn.execute("""DELETE FROM camera_image_chunks
                        WHERE received_at < now() - interval '5 minutes'""")
                    last_cleanup = monotonic()
                image = conn.execute("""WITH ready AS (
                    SELECT chunks.capture_id, transfer_id, image_size
                    FROM camera_image_chunks chunks JOIN plate_captures capture ON capture.id=chunks.capture_id
                    WHERE capture.status='pending'
                    GROUP BY chunks.capture_id, transfer_id, image_size
                    HAVING count(*) = (image_size + 8191) / 8192
                    ORDER BY min(received_at) LIMIT 1
                )
                SELECT ready.capture_id, string_agg(jpeg_part, ''::bytea ORDER BY part_index) AS jpeg
                FROM ready JOIN camera_image_chunks USING (capture_id, transfer_id, image_size)
                GROUP BY ready.capture_id""").fetchone()
            if image:
                complete_upload(image)
                continue
        except Exception:
            log.exception('MQTT camera image could not be processed')
            stop.wait(2)
        stop.wait(0.5)


def complete_upload(image):
    capture_id = image['capture_id']
    try:
        save_capture(capture_id, image['jpeg'])
    except HTTPException as error:
        if error.status_code not in (404, 422):
            raise
        if error.status_code == 422:
            with transaction(workflow=True) as conn:
                conn.execute("UPDATE plate_captures SET status='failed' WHERE id=%s AND status='pending'", (capture_id,))
    with transaction() as conn:
        conn.execute('DELETE FROM camera_image_chunks WHERE capture_id=%s', (capture_id,))
