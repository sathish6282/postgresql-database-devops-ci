-- Run only against the local demonstration database after applying migrations.
-- EXPLAIN ANALYZE actually executes the SELECT. Small tables may use a seq scan.
EXPLAIN (ANALYZE, BUFFERS)
SELECT order_id, total_amount, status, created_at
FROM shop.orders
WHERE customer_id = 1
ORDER BY created_at DESC
LIMIT 20;
