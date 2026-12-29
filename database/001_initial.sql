CREATE TABLE IF NOT EXISTS rfid_cards (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    uid text NOT NULL UNIQUE CHECK (uid ~ '^([0-9A-F]{2}){4}$|^([0-9A-F]{2}){7}$|^([0-9A-F]{2}){10}$'),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'blocked')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS parking_slots (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    sensor_channel smallint NOT NULL UNIQUE CHECK (sensor_channel BETWEEN 1 AND 4),
    occupied boolean,
    updated_at timestamptz
);

INSERT INTO parking_slots (code, sensor_channel) VALUES ('A1', 1), ('A2', 2), ('A3', 3), ('A4', 4)
ON CONFLICT (sensor_channel) DO NOTHING;

CREATE TABLE IF NOT EXISTS parking_sessions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    card_id bigint NOT NULL REFERENCES rfid_cards,
    slot_id bigint REFERENCES parking_slots,
    license_plate text,
    gate_device_id text NOT NULL,
    passage_command_id uuid,
    entered_at timestamptz,
    exited_at timestamptz,
    status text NOT NULL CHECK (status IN ('awaiting_entry_capture', 'awaiting_entry_review', 'entry_allowed',
        'in_parking', 'awaiting_exit_capture', 'awaiting_exit_review', 'awaiting_payment', 'exit_allowed', 'closed', 'cancelled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (exited_at IS NULL OR (entered_at IS NOT NULL AND exited_at >= entered_at))
);

CREATE UNIQUE INDEX IF NOT EXISTS one_open_session_per_card ON parking_sessions (card_id)
WHERE status NOT IN ('closed', 'cancelled');
CREATE UNIQUE INDEX IF NOT EXISTS one_open_session_per_slot ON parking_sessions (slot_id)
WHERE slot_id IS NOT NULL AND status NOT IN ('closed', 'cancelled');
CREATE UNIQUE INDEX IF NOT EXISTS one_active_operation_per_gate ON parking_sessions (gate_device_id)
WHERE status IN ('awaiting_entry_capture', 'awaiting_entry_review', 'entry_allowed',
    'awaiting_exit_capture', 'awaiting_exit_review', 'awaiting_payment', 'exit_allowed');
CREATE INDEX IF NOT EXISTS parking_sessions_history ON parking_sessions (created_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS payments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id bigint NOT NULL REFERENCES parking_sessions,
    order_code text NOT NULL UNIQUE,
    amount_vnd integer NOT NULL CHECK (amount_vnd > 0),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid', 'expired', 'failed')),
    provider_txn_id text UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    paid_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_payment_per_session ON payments (session_id) WHERE status IN ('pending', 'paid');

CREATE TABLE IF NOT EXISTS plate_captures (
    id uuid PRIMARY KEY,
    session_id bigint NOT NULL REFERENCES parking_sessions,
    direction text NOT NULL CHECK (direction IN ('entry', 'exit')),
    camera_id text NOT NULL,
    object_key text UNIQUE,
    captured_at timestamptz,
    ocr_plate text,
    ocr_confidence double precision CHECK (ocr_confidence BETWEEN 0 AND 1),
    confirmed_plate text,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'needs_review', 'failed')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS plate_captures_session ON plate_captures (session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS mqtt_events (
    device_id text NOT NULL,
    event_id text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, event_id)
);

CREATE TABLE IF NOT EXISTS mqtt_outbox (
    id uuid PRIMARY KEY,
    topic text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    published_at timestamptz
);
CREATE INDEX IF NOT EXISTS mqtt_outbox_pending ON mqtt_outbox (created_at) WHERE published_at IS NULL;
