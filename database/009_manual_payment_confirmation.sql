ALTER TABLE payments ADD COLUMN confirmed_by_account_id uuid REFERENCES parking_accounts(id);

ALTER TABLE payments ADD CONSTRAINT manual_confirmation_requires_paid
CHECK (confirmed_by_account_id IS NULL OR (status='paid' AND paid_at IS NOT NULL));
