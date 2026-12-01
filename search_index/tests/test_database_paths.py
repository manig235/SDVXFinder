import json
import io
import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tools.database_paths import database_path, is_network_path
from search_index.index import connect
from tools import migrate_databases


class DatabasePathsTest(unittest.TestCase):
    def test_network_hash_preserves_block_order_and_partial_last_block(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "blocks"
            data = b"first" * (2 * 1024 * 1024) + b"second" * (2 * 1024 * 1024) + b"tail"
            path.write_bytes(data)
            with patch.object(migrate_databases, "is_network_path", return_value=True):
                self.assertEqual(migrate_databases.sha256(path), hashlib.sha256(data).hexdigest())
                path.write_bytes(b"")
                self.assertEqual(migrate_databases.sha256(path), hashlib.sha256(b"").hexdigest())

    def test_shared_root_routes_only_primary_databases(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            root = Path(directory).resolve()
            target = root / "external"
            (root / "database-paths.local.json").write_text(
                json.dumps({"database_root": str(target)}), encoding="utf-8")
            self.assertEqual(database_path(root / "search_index/index.sqlite", root),
                             target / "search_index/index.sqlite")
            custom = root / "search_index/custom.sqlite"
            self.assertEqual(database_path(custom, root), custom)
            with patch.dict(os.environ, {"SDVX_DATABASE_ROOT": str(root / "override")}):
                self.assertEqual(database_path(root / "corpus/corpus.sqlite", root),
                                 root / "override/corpus/corpus.sqlite")

    def test_local_fallback_and_unc_detection(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            root = Path(directory).resolve()
            path = root / "search_index/index.sqlite"
            self.assertEqual(database_path(path, root), path)
        self.assertTrue(is_network_path(r"\\server\shared\index.sqlite"))
        self.assertFalse(is_network_path("C:/data/index.sqlite"))

    def test_shared_connection_uses_rollback_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "index.sqlite"
            with patch("search_index.index.is_network_path", return_value=True):
                db = connect(path)
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "delete")
                db.close()
            db = connect(path, readonly=True)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM charts").fetchone()[0], 0)
            db.close()

    def test_migration_verifies_copy_before_removing_original(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "project"
            destination = Path(directory) / "shared"
            source = root / "db/test.sqlite"
            source.parent.mkdir(parents=True)
            db = sqlite3.connect(source)
            db.execute("CREATE TABLE evidence(value)")
            db.execute("INSERT INTO evidence VALUES ('preserved')")
            db.commit()
            db.close()
            with patch.object(migrate_databases, "ROOT", root), \
                    patch.object(migrate_databases, "DATABASES", ("db/test.sqlite",)), \
                    patch("sys.stdout", new_callable=io.StringIO):
                with patch("sys.argv", ["migrate", str(destination)]):
                    migrate_databases.main()
                self.assertTrue(source.is_file())
                self.assertEqual(source.read_bytes(), (destination / "db/test.sqlite").read_bytes())
                # A modified original must never be removed using old checksums.
                original = source.read_bytes()
                source.write_bytes(original + b"changed")
                with patch("sys.argv", ["migrate", str(destination), "--remove-originals"]):
                    with self.assertRaisesRegex(ValueError, "changed since migration"):
                        migrate_databases.main()
                source.write_bytes(original)
                with patch("sys.argv", ["migrate", str(destination), "--remove-originals"]):
                    migrate_databases.main()
                self.assertFalse(source.exists())
                db = sqlite3.connect(destination / "db/test.sqlite")
                self.assertEqual(db.execute("SELECT value FROM evidence").fetchone()[0], "preserved")
                db.close()
