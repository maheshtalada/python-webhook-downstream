-- Run once to bootstrap the database
-- psql -U postgres -c "CREATE DATABASE webhook_db;"
-- psql -U postgres -c "CREATE USER webhook_user WITH PASSWORD 'changeme';"
-- psql -U postgres -c "GRANT ALL PRIVILEGES ON DATABASE webhook_db TO webhook_user;"
-- psql -U webhook_user -d webhook_db -f schema.sql

CREATE TABLE IF NOT EXISTS customers (
    -- surrogate PK
    id              SERIAL          PRIMARY KEY,

    -- business key (upsert target)
    customer_id     VARCHAR(100)    NOT NULL UNIQUE,

    -- personal info
    first_name      VARCHAR(100)    NOT NULL,
    last_name       VARCHAR(100)    NOT NULL,
    email           VARCHAR(255)    NOT NULL,
    phone           VARCHAR(30),

    -- address
    address_line1   VARCHAR(255),
    address_line2   VARCHAR(255),
    city            VARCHAR(100),
    state           VARCHAR(100),
    zip_code        VARCHAR(20),
    country         CHAR(2)         NOT NULL DEFAULT 'US',

    -- lifecycle
    status          VARCHAR(50)     NOT NULL DEFAULT 'active',   -- active | inactive | suspended
    source_system   VARCHAR(100)    NOT NULL DEFAULT 'upstream',

    -- full raw payload for auditability
    raw_payload     JSONB,

    -- timestamps (server-managed)
    received_at     TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_customers_email      ON customers (email);
CREATE INDEX IF NOT EXISTS idx_customers_status     ON customers (status);
CREATE INDEX IF NOT EXISTS idx_customers_received   ON customers (received_at DESC);
CREATE INDEX IF NOT EXISTS idx_customers_raw_gin    ON customers USING GIN (raw_payload);
