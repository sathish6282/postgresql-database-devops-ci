-- Supports order history queries by customer and newest order first.
CREATE INDEX idx_orders_customer_created
    ON shop.orders (customer_id, created_at DESC);
