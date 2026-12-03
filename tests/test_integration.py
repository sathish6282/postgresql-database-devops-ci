"""Destructive integration tests: only use the disposable app_test database."""
import os
import unittest
from dataclasses import replace

from dbops import MigrationError, discover_migrations, run


class PostgreSQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        url = os.getenv("DATABASE_URL")
        if not url:
            if os.getenv("REQUIRE_DB_TESTS") == "1":
                raise RuntimeError("DATABASE_URL is required in CI")
            raise unittest.SkipTest("Set DATABASE_URL to a disposable app_test database")
        import psycopg
        cls.pg = psycopg
        cls.conn = psycopg.connect(url, autocommit=True)
        cls.addClassCleanup(cls.conn.close)
        if cls.conn.execute("SELECT current_database()").fetchone()[0] != "app_test":
            raise RuntimeError("Refusing destructive tests outside database app_test")
        cls.migrations = discover_migrations()

    def reset(self):
        self.conn.execute("DROP SCHEMA IF EXISTS shop CASCADE")
        self.conn.execute("DROP TABLE IF EXISTS public.dbops_migrations")

    def setUp(self):
        self.reset()
        self.addCleanup(self.reset)

    def relation_exists(self, name):
        return self.conn.execute("SELECT to_regclass(%s) IS NOT NULL", (name,)).fetchone()[0]

    def test_apply_idempotent_and_status(self):
        self.assertEqual(len(run(self.conn, "apply", self.migrations)), 2)
        self.assertEqual(run(self.conn, "apply", self.migrations), ["No pending migrations"])
        self.assertTrue(self.relation_exists("shop.orders"))
        self.assertTrue(all(s.startswith("APPLIED") for s in run(self.conn, "status", self.migrations)))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM public.dbops_migrations").fetchone()[0], 2)

    def insert_order(self):
        customer_id = self.conn.execute(
            "INSERT INTO shop.customers(email, full_name) VALUES (%s, %s) RETURNING customer_id",
            ("test@example.invalid", "Demo Customer"),
        ).fetchone()[0]
        self.conn.execute("INSERT INTO shop.orders(customer_id, total_amount) VALUES (%s, %s)", (customer_id, 25))
        return customer_id

    def test_constraints(self):
        run(self.conn, "apply", self.migrations)
        customer_id = self.insert_order()
        with self.assertRaises(self.pg.errors.UniqueViolation):
            self.conn.execute("INSERT INTO shop.customers(email, full_name) VALUES ('test@example.invalid', 'Duplicate')")
        with self.assertRaises(self.pg.errors.ForeignKeyViolation):
            self.conn.execute("INSERT INTO shop.orders(customer_id, total_amount) VALUES (-1, 10)")
        with self.assertRaises(self.pg.errors.CheckViolation):
            self.conn.execute("INSERT INTO shop.orders(customer_id, total_amount) VALUES (%s, -1)", (customer_id,))
        with self.assertRaises(self.pg.errors.CheckViolation):
            self.conn.execute("UPDATE shop.orders SET status = 'invalid'")

    def test_rollback_reapply_preserves_data(self):
        run(self.conn, "apply", self.migrations)
        self.insert_order()
        self.assertTrue(self.relation_exists("shop.idx_orders_customer_created"))
        run(self.conn, "rollback", self.migrations)
        self.assertFalse(self.relation_exists("shop.idx_orders_customer_created"))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM shop.orders").fetchone()[0], 1)
        self.assertTrue(run(self.conn, "status", self.migrations)[1].startswith("PENDING"))
        run(self.conn, "apply", self.migrations)
        self.assertTrue(self.relation_exists("shop.idx_orders_customer_created"))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM shop.orders").fetchone()[0], 1)

    def test_full_rollback(self):
        run(self.conn, "apply", self.migrations)
        run(self.conn, "rollback", self.migrations, steps=2)
        self.assertFalse(self.relation_exists("shop.orders"))
        self.assertTrue(all(s.startswith("PENDING") for s in run(self.conn, "status", self.migrations)))

    def test_failed_migration_is_atomic(self):
        broken = replace(self.migrations[1], up="CREATE TABLE shop.partial_change(id int); SELECT * FROM shop.nonexistent;")
        with self.assertRaises(self.pg.errors.UndefinedTable):
            run(self.conn, "apply", [self.migrations[0], broken])
        self.assertFalse(self.relation_exists("shop.orders"))
        self.assertFalse(self.relation_exists("shop.partial_change"))
        self.assertFalse(self.relation_exists("public.dbops_migrations"))

    def test_drift_blocks_changes(self):
        run(self.conn, "apply", self.migrations)
        self.conn.execute("UPDATE public.dbops_migrations SET checksum = 'changed' WHERE version = %s", (self.migrations[0].version,))
        with self.assertRaisesRegex(MigrationError, "Checksum mismatch"):
            run(self.conn, "rollback", self.migrations)
        self.assertTrue(self.relation_exists("shop.idx_orders_customer_created"))
