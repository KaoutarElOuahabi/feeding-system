-- =====================================================================
-- Feeding System -- PostgreSQL schema
-- Suprajit RM ordering / warehouse feeding (PRETTL-style)
--
-- Run once:  psql -U postgres -d feeding -f schema.sql
-- =====================================================================

-- 1. Users  (login = Personnel ID + password)
CREATE TABLE users (
    id              SERIAL PRIMARY KEY,
    personnel_id    VARCHAR(20)  UNIQUE NOT NULL,
    full_name       VARCHAR(120) NOT NULL,
    password_hash   VARCHAR(255) NOT NULL,
    role            VARCHAR(20)  NOT NULL DEFAULT 'team_leader',
                    -- 'team_leader' | 'logistics' | 'admin'
    is_active       BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMP    NOT NULL DEFAULT NOW()
);

-- 2. Production lines  (Antolin Sun-Visor, Audi DS, ...)
CREATE TABLE production_lines (
    id          SERIAL PRIMARY KEY,
    name        VARCHAR(120) UNIQUE NOT NULL,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE
);

-- 3. Part numbers  (the assembly produced on a line, e.g. Z165053670)
CREATE TABLE part_numbers (
    id                  SERIAL PRIMARY KEY,
    part_number         VARCHAR(40) NOT NULL,
    production_line_id  INT NOT NULL REFERENCES production_lines(id),
    description         VARCHAR(200),
    UNIQUE (part_number, production_line_id)
);

-- 4. Materials  (raw components, e.g. 50025804, 10005307)
--    material_code kept as TEXT to avoid scientific-notation corruption
CREATE TABLE materials (
    material_code   VARCHAR(40) PRIMARY KEY,
    description     VARCHAR(200)
);

-- 5. Bill of materials  (which materials belong to a part number)
CREATE TABLE bom (
    id              SERIAL PRIMARY KEY,
    part_number_id  INT NOT NULL REFERENCES part_numbers(id) ON DELETE CASCADE,
    material_code   VARCHAR(40) NOT NULL REFERENCES materials(material_code),
    qty_per_unit    NUMERIC(12,3) DEFAULT 1,
    UNIQUE (part_number_id, material_code)
);

-- 6. Stock  (sourced from SAP LT10: material + storage type/bin + qty)
CREATE TABLE stock (
    id              SERIAL PRIMARY KEY,
    material_code   VARCHAR(40) NOT NULL REFERENCES materials(material_code),
    storage_type    VARCHAR(10),          -- ST: 211 (WH), 981 (AUDIT), etc.
    storage_bin     VARCHAR(30),
    quantity        NUMERIC(14,3) NOT NULL DEFAULT 0,
    last_updated    TIMESTAMP NOT NULL DEFAULT NOW(),
    UNIQUE (material_code, storage_type, storage_bin)
);
CREATE INDEX idx_stock_material ON stock(material_code);

-- 7. Requests  (the demand header created by production)
CREATE TABLE requests (
    id                  SERIAL PRIMARY KEY,
    production_line_id  INT NOT NULL REFERENCES production_lines(id),
    part_number_id      INT REFERENCES part_numbers(id),
    requested_by        INT NOT NULL REFERENCES users(id),
    created_at          TIMESTAMP NOT NULL DEFAULT NOW(),
    note                TEXT
);

-- 8. Request lines  (one row per requested material; status lives here)
CREATE TABLE request_lines (
    id              SERIAL PRIMARY KEY,
    request_id      INT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    material_code   VARCHAR(40) NOT NULL REFERENCES materials(material_code),
    quantity        NUMERIC(14,3) NOT NULL CHECK (quantity > 0),
    status          VARCHAR(15) NOT NULL DEFAULT 'SENT',
                    -- SENT | IN_PROGRESS | CONFIRMED | CANCELLED
    storage_unit    VARCHAR(30),          -- scanned by warehouse
    prepared_by     INT REFERENCES users(id),
    prepared_at     TIMESTAMP,
    received_at     TIMESTAMP,
    created_at      TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_reqlines_status  ON request_lines(status);
CREATE INDEX idx_reqlines_request ON request_lines(request_id);

-- 9. Stock import log  (audit each LT10 ingestion)
CREATE TABLE stock_import_log (
    id              SERIAL PRIMARY KEY,
    source_file     VARCHAR(255),
    rows_loaded     INT,
    status          VARCHAR(20),          -- OK | FAILED
    message         TEXT,
    imported_at     TIMESTAMP NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------
-- Convenience view: the warehouse "Sent" queue with current stock.
-- Backs the Warehouse Preparation screen.
-- ---------------------------------------------------------------------
CREATE VIEW v_open_requests AS
SELECT
    rl.id              AS line_id,
    r.id               AS request_id,
    pl.name            AS production_line,
    pn.part_number,
    rl.material_code,
    m.description      AS material_desc,
    rl.quantity        AS qty_requested,
    rl.status,
    r.created_at       AS requested_at,
    COALESCE(s.qty_on_hand, 0) AS qty_in_stock
FROM request_lines rl
JOIN requests r           ON r.id = rl.request_id
JOIN production_lines pl  ON pl.id = r.production_line_id
LEFT JOIN part_numbers pn ON pn.id = r.part_number_id
JOIN materials m          ON m.material_code = rl.material_code
LEFT JOIN (
    SELECT material_code, SUM(quantity) AS qty_on_hand
    FROM stock GROUP BY material_code
) s ON s.material_code = rl.material_code
WHERE rl.status = 'SENT'
ORDER BY r.created_at;

-- ---------------------------------------------------------------------
-- Minimal seed so you can test immediately (delete later)
-- Default password below is the bcrypt hash of "Prettl5260" -- change it.
-- ---------------------------------------------------------------------
INSERT INTO users (personnel_id, full_name, password_hash, role) VALUES
  ('5260', 'Team Leader', '$2b$12$REPLACE_WITH_REAL_BCRYPT_HASH', 'team_leader'),
  ('9001', 'Logistics',   '$2b$12$REPLACE_WITH_REAL_BCRYPT_HASH', 'logistics');

INSERT INTO production_lines (name) VALUES
  ('Antolin Sun-Visor'), ('Audi DS');
