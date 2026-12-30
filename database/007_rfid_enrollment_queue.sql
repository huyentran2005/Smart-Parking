CREATE TABLE rfid_enrollment_queue (
    uid text PRIMARY KEY CHECK (uid ~ '^([0-9A-F]{2}){4}$|^([0-9A-F]{2}){7}$|^([0-9A-F]{2}){10}$'),
    scanned_at timestamptz NOT NULL
);

CREATE INDEX rfid_enrollment_recent ON rfid_enrollment_queue (scanned_at DESC);

CREATE TRIGGER dashboard_rfid_enrollment AFTER INSERT OR UPDATE OR DELETE ON rfid_enrollment_queue
FOR EACH ROW EXECUTE FUNCTION notify_dashboard_change('cards');
