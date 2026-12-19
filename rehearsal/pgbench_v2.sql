\set id random(1, :rows)
\set cid random(1, 50000)
SELECT amount_cents FROM orders WHERE id = :id;
UPDATE orders SET amount_cents = amount_cents + 1 WHERE id = :id;
UPDATE customers SET name = name WHERE id = :cid;
