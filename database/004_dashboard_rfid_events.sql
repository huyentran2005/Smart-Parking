CREATE TRIGGER dashboard_rfid_cards AFTER INSERT OR UPDATE OR DELETE ON rfid_cards
FOR EACH ROW EXECUTE FUNCTION notify_dashboard_change('cards');
