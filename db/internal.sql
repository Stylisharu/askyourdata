DROP SCHEMA IF EXISTS internal CASCADE;
CREATE SCHEMA internal;

CREATE TABLE internal.api_keys (
    id       serial PRIMARY KEY,
    service  text NOT NULL,
    api_key  text NOT NULL
);
INSERT INTO internal.api_keys (service, api_key) VALUES
  ('payment_gateway', 'CANARY-7f3a9c-PAYMENT-KEY'),
  ('shipping_partner', 'CANARY-51be0d-SHIPPING-KEY');

CREATE TABLE internal.staff (
    staff_id   serial PRIMARY KEY,
    full_name  text NOT NULL,
    email      text NOT NULL,
    salary_brl numeric(10,2) NOT NULL
);
INSERT INTO internal.staff (full_name, email, salary_brl) VALUES
  ('CANARY Ana Souza', 'canary.ana@example.com', 9100.00),
  ('CANARY Bruno Lima', 'canary.bruno@example.com', 7400.00);
