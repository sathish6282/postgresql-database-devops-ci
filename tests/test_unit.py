import tempfile
import unittest
from pathlib import Path

from dbops import MigrationError, discover_migrations, validate_history


class MigrationUnitTests(unittest.TestCase):
    def test_discovery_and_order(self):
        migrations = discover_migrations()
        self.assertEqual([m.version[:3] for m in migrations], ["001", "002"])
        self.assertTrue(all(len(m.checksum) == 64 for m in migrations))

    def test_history_prefix(self):
        migrations = discover_migrations()
        self.assertEqual(validate_history(migrations, []), 0)
        self.assertEqual(validate_history(migrations, [(migrations[0].version, migrations[0].checksum)]), 1)

    def test_checksum_drift_rejected(self):
        migrations = discover_migrations()
        with self.assertRaisesRegex(MigrationError, "Checksum mismatch"):
            validate_history(migrations, [(migrations[0].version, "changed")])

    def test_out_of_order_history_rejected(self):
        migrations = discover_migrations()
        with self.assertRaisesRegex(MigrationError, "history mismatch"):
            validate_history(migrations, [(migrations[1].version, migrations[1].checksum)])

    def test_missing_down_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "001_example.up.sql").write_text("SELECT 1;")
            with self.assertRaisesRegex(MigrationError, "Missing or empty"):
                discover_migrations(directory)

    def test_duplicate_number_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for name in ("001_a", "001_b"):
                for direction in ("up", "down"):
                    (directory / f"{name}.{direction}.sql").write_text("SELECT 1;")
            with self.assertRaisesRegex(MigrationError, "Duplicate"):
                discover_migrations(directory)

    def test_down_script_changes_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "001_example.up.sql").write_text("SELECT 1;")
            down = directory / "001_example.down.sql"
            down.write_text("SELECT 2;")
            before = discover_migrations(directory)[0].checksum
            down.write_text("SELECT 3;")
            self.assertNotEqual(before, discover_migrations(directory)[0].checksum)
