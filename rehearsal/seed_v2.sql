-- Lockdress template schema + seed. psql -v rows=N. Two tables: customers (50k) and orders (N rows).
-- Columns chosen for the corpus: orders.note is nullable but never null (SET NOT NULL target),
-- customers.email likewise, orders.customer_id always references an existing customer (FK target).
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS customers;
CREATE TABLE customers (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email      text,
  name       text NOT NULL,
  country    text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO customers (email, name, country, created_at)
SELECT 'c' || g || '@example.test', 'Customer ' || g, (ARRAY['ID','SG','US','DE','JP'])[1 + g % 5],
       timestamptz '2025-01-01' + (g % 31536000) * interval '1 second'
FROM generate_series(1, 50000) g;

CREATE TABLE orders (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  customer_id  integer     NOT NULL,
  status       text        NOT NULL,
  amount_cents integer     NOT NULL,
  note         text,
  created_at   timestamptz NOT NULL DEFAULT now()
);
INSERT INTO orders (customer_id, status, amount_cents, note, created_at)
SELECT 1 + ((g::bigint * 7919) % 50000)::int,
       (ARRAY['NEW','Paid','shipped','REFUNDED'])[1 + g % 4],
       ((g::bigint * 31) % 100000)::int,
       md5(g::text),
       timestamptz '2026-01-01' + (g % 31536000) * interval '1 second'
FROM generate_series(1, :rows) g;
VACUUM ANALYZE customers;
VACUUM ANALYZE orders;
