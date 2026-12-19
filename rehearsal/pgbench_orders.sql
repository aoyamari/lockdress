\set id random(1, 1000000)
SELECT amount_cents FROM orders WHERE id = :id;
UPDATE orders SET amount_cents = amount_cents + 1 WHERE id = :id;
