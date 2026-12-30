CREATE TABLE camera_image_chunks (
    capture_id uuid NOT NULL REFERENCES plate_captures(id) ON DELETE CASCADE,
    transfer_id bytea NOT NULL CHECK (octet_length(transfer_id) = 8),
    image_size integer NOT NULL CHECK (image_size BETWEEN 1 AND 2000000),
    part_index integer NOT NULL CHECK (part_index >= 0 AND part_index < (image_size + 8191) / 8192),
    jpeg_part bytea NOT NULL CHECK (octet_length(jpeg_part) = LEAST(8192, image_size - part_index * 8192)),
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (capture_id, transfer_id, part_index)
);
