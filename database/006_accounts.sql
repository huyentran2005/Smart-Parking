CREATE TABLE parking_accounts (
    id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    role text NOT NULL DEFAULT 'operator' CHECK (role IN ('admin', 'operator')),
    approved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX parking_owner_account ON parking_accounts (role) WHERE role='admin';

CREATE TABLE parking_email_verifications (
    email text PRIMARY KEY,
    token_hash bytea NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    sent_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE parking_auth_limits (
    purpose text NOT NULL,
    subject text NOT NULL,
    attempts integer NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (purpose, subject)
);
