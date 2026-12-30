CREATE FUNCTION notify_dashboard_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('parking_dashboard', TG_ARGV[0]);
    RETURN NULL;
END;
$$;

CREATE TRIGGER dashboard_slots AFTER INSERT OR UPDATE OR DELETE ON parking_slots
FOR EACH ROW EXECUTE FUNCTION notify_dashboard_change('parking');

CREATE TRIGGER dashboard_settings AFTER INSERT OR UPDATE OR DELETE ON parking_settings
FOR EACH ROW EXECUTE FUNCTION notify_dashboard_change('parking');

CREATE TRIGGER dashboard_sessions AFTER INSERT OR UPDATE OR DELETE ON parking_sessions
FOR EACH ROW EXECUTE FUNCTION notify_dashboard_change('sessions');

CREATE TRIGGER dashboard_payments AFTER INSERT OR UPDATE OR DELETE ON payments
FOR EACH ROW EXECUTE FUNCTION notify_dashboard_change('sessions');

CREATE TRIGGER dashboard_captures AFTER INSERT OR UPDATE OR DELETE ON plate_captures
FOR EACH ROW EXECUTE FUNCTION notify_dashboard_change('captures');
