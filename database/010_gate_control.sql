CREATE TABLE gate_control_commands (
    id uuid PRIMARY KEY,
    gate_device_id text NOT NULL,
    action text NOT NULL CHECK (action IN ('manual-open', 'manual-close')),
    status text NOT NULL CHECK (status IN ('queued', 'published', 'completed', 'rejected', 'expired')),
    result text,
    requested_by_account_id uuid NOT NULL REFERENCES parking_accounts(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);

CREATE UNIQUE INDEX one_pending_gate_control_command
ON gate_control_commands (gate_device_id)
WHERE status IN ('queued', 'published');

CREATE INDEX gate_control_commands_recent
ON gate_control_commands (gate_device_id, created_at DESC);

CREATE TABLE gate_control_state (
    gate_device_id text PRIMARY KEY,
    state text NOT NULL CHECK (state IN ('unknown', 'open', 'closed')) DEFAULT 'unknown',
    last_command_id uuid REFERENCES gate_control_commands(id),
    updated_at timestamptz NOT NULL DEFAULT now()
);
