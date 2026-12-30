ALTER TABLE payments ADD COLUMN bank_bin text, ADD COLUMN account_no text;

WITH last_qr AS (
    SELECT DISTINCT ON (p.id) p.id, o.payload->>'bank_bin' AS bank_bin, o.payload->>'account_no' AS account_no
    FROM payments p JOIN mqtt_outbox o ON o.payload->>'order_code'=p.order_code
    WHERE p.status='pending' AND o.topic LIKE '%/commands/show-payment'
      AND o.payload->>'bank_bin' ~ '^[0-9]{6}$' AND o.payload->>'account_no' ~ '^[0-9]{1,19}$'
    ORDER BY p.id, o.published_at DESC NULLS LAST, o.created_at DESC
)
UPDATE payments p SET bank_bin=q.bank_bin, account_no=q.account_no
FROM last_qr q WHERE p.id=q.id;

ALTER TABLE payments ADD CONSTRAINT valid_payment_recipient CHECK (
    (bank_bin IS NULL AND account_no IS NULL)
    OR (bank_bin IS NOT NULL AND account_no IS NOT NULL
        AND bank_bin ~ '^[0-9]{6}$' AND account_no ~ '^[0-9]{1,19}$')
);
