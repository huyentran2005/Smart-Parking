CREATE TABLE parking_settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    fee_vnd integer NOT NULL CHECK (fee_vnd > 0),
    ir_sensor_count smallint NOT NULL CHECK (ir_sensor_count BETWEEN 1 AND 4)
);

CREATE VIEW active_parking_slots AS
SELECT * FROM parking_slots
WHERE sensor_channel <= COALESCE((SELECT ir_sensor_count FROM parking_settings WHERE id), 4);
