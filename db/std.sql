CREATE SCHEMA IF NOT EXISTS std;
COMMENT ON SCHEMA std IS 'The business''s own sales data in a standard shape';

CREATE TABLE IF NOT EXISTS std.customers (
    customer_id  text PRIMARY KEY,
    name         text,
    email        text,
    phone        text,
    city         text,
    first_seen   date,
    source       text NOT NULL
);
COMMENT ON TABLE std.customers IS 'People who bought from the business';
COMMENT ON COLUMN std.customers.customer_id IS 'Key made from the data source, e.g. square:ABC or file:3f2a:ava patel|newark';
COMMENT ON COLUMN std.customers.first_seen IS 'Date of the customer''s first order or sign-up';
COMMENT ON COLUMN std.customers.source IS 'Where this row came from (a file layout or a connected tool)';

CREATE TABLE IF NOT EXISTS std.products (
    product_id   text PRIMARY KEY,
    name         text NOT NULL,
    category     text,
    price        numeric(12,2),
    source       text NOT NULL
);
COMMENT ON TABLE std.products IS 'Products and services the business sells';
COMMENT ON COLUMN std.products.price IS 'Current list price';
COMMENT ON COLUMN std.products.source IS 'Where this row came from (a file layout or a connected tool)';

CREATE TABLE IF NOT EXISTS std.orders (
    order_id        text PRIMARY KEY,
    order_number    text,
    ordered_at      timestamp NOT NULL,
    customer_id     text REFERENCES std.customers ON DELETE SET NULL,
    channel         text,
    payment_method  text,
    status          text,
    discount        numeric(12,2) NOT NULL DEFAULT 0,
    total           numeric(12,2) NOT NULL,
    currency        text,
    extra           jsonb,
    source          text NOT NULL,
    synced_at       timestamp NOT NULL DEFAULT now()
);
COMMENT ON TABLE std.orders IS 'One row per sale (order, receipt or invoice)';
COMMENT ON COLUMN std.orders.order_number IS 'The order or receipt number the owner sees in their own tool';
COMMENT ON COLUMN std.orders.ordered_at IS 'When the sale happened (local time)';
COMMENT ON COLUMN std.orders.channel IS 'How the sale was made, e.g. In-store, Online, Delivery';
COMMENT ON COLUMN std.orders.status IS 'e.g. completed, open, canceled, refunded; NULL when the source has no status';
COMMENT ON COLUMN std.orders.discount IS 'Discount given on the order, in currency units';
COMMENT ON COLUMN std.orders.total IS 'Amount the customer paid for the order, after discounts, in currency units';
COMMENT ON COLUMN std.orders.extra IS 'Other fields from the source that have no standard column';
COMMENT ON COLUMN std.orders.source IS 'Where this row came from (a file layout or a connected tool)';
CREATE INDEX IF NOT EXISTS orders_ordered_at_idx ON std.orders (ordered_at);
CREATE INDEX IF NOT EXISTS orders_customer_idx ON std.orders (customer_id);
CREATE INDEX IF NOT EXISTS orders_source_idx ON std.orders (source);

CREATE TABLE IF NOT EXISTS std.order_items (
    order_id      text NOT NULL REFERENCES std.orders ON DELETE CASCADE,
    line_no       int NOT NULL,
    product_id    text REFERENCES std.products ON DELETE SET NULL,
    product_name  text,
    category      text,
    quantity      numeric(12,3) NOT NULL DEFAULT 1,
    unit_price    numeric(12,2),
    line_total    numeric(12,2),
    PRIMARY KEY (order_id, line_no)
);
COMMENT ON TABLE std.order_items IS 'Products in each order (one row per line on the receipt)';
COMMENT ON COLUMN std.order_items.product_name IS 'Product name as sold (kept even if the product is later removed)';
COMMENT ON COLUMN std.order_items.line_total IS 'quantity x unit_price for this line, before order-level discounts';
CREATE INDEX IF NOT EXISTS order_items_product_idx ON std.order_items (product_id);

CREATE SCHEMA IF NOT EXISTS ingest;
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA ingest;

CREATE TABLE IF NOT EXISTS ingest.connections (
    source            text PRIMARY KEY,
    kind              text NOT NULL CHECK (kind IN ('file', 'square', 'sheet')),
    label             text NOT NULL,
    status            text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'error', 'disconnected')),
    mapping           jsonb,
    access_token      bytea,
    refresh_token     bytea,
    token_expires_at  timestamptz,
    sync_cursor       text,
    last_synced_at    timestamptz,
    last_error        text,
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ingest.sync_runs (
    run_id       bigserial PRIMARY KEY,
    source       text NOT NULL,
    trigger      text NOT NULL CHECK (trigger IN ('upload', 'schedule', 'manual', 'connect')),
    started_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz,
    status       text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'error')),
    rows_read    int NOT NULL DEFAULT 0,
    inserted     int NOT NULL DEFAULT 0,
    updated      int NOT NULL DEFAULT 0,
    skipped      int NOT NULL DEFAULT 0,
    message      text
);
CREATE INDEX IF NOT EXISTS sync_runs_source_idx ON ingest.sync_runs (source, started_at DESC);

CREATE TABLE IF NOT EXISTS ingest.raw_batches (
    batch_id     bigserial PRIMARY KEY,
    source       text,
    run_id       bigint REFERENCES ingest.sync_runs ON DELETE SET NULL,
    filename     text,
    content      bytea NOT NULL,
    status       text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'loaded', 'discarded')),
    received_at  timestamptz NOT NULL DEFAULT now()
);
