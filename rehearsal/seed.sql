-- Template DB schema + seed. :rows is set by psql -v rows=N
DROP TABLE IF EXISTS orders;
CREATE TABLE orders (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  customer_id integer      NOT NULL,
  status      text         NOT NULL,
  amount_cents integer     NOT NULL,
  note        text,
  created_at  timestamptz  NOT NULL DEFAULT now()
);
INSERT INTO orders (customer_id, status, amount_cents, note, created_at)
SELECT ((g::bigint * 7919) % 50000)::int,
       (ARRAY['new','paid','shipped','refunded'])[1 + g % 4],
       ((g::bigint * 31) % 100000)::int,
       md5(g::text),
       timestamptz '2026-01-01' + (g % 31536000) * interval '1 second'
FROM generate_series(1, :rows) g;
ANALYZE orders;
