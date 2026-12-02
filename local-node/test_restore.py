import base64
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import restore


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        key = root / "key"
        key.write_text(base64.urlsafe_b64encode(os.urandom(32)).decode(), encoding="ascii")
        env = patch.dict(os.environ, {"PERFECTA_BACKUP_KEY_FILE": str(key), "PERFECTA_BACKUP_DIR": str(root / "backups")})
        env.start()
        self.addCleanup(env.stop)

    def test_import_stream_matches_verified_archive(self):
        from unittest.mock import MagicMock
        payload = b"PGDMP" + os.urandom(50000)
        process = MagicMock()
        process.stdout = BytesIO(payload)
        process.wait.return_value = 0
        process.poll.return_value = 0
        with patch.object(restore.agent.subprocess, "Popen", return_value=process):
            manifest = restore.agent.encrypt_dump(["fake-pg-dump"], os.environ.copy(), "test")
        self.assertTrue(restore.agent.verify_backup(manifest["file"])["verified"])
        self.assertEqual(b"".join(restore.archive_chunks(manifest["file"])), payload)

    def test_refuses_occupied_database_before_import(self):
        with patch.object(restore.agent, "verify_backup"), patch.object(restore, "compose") as compose, patch.object(restore, "local_psql") as sql:
            sql.return_value.stdout = b"1\n"
            with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                restore.restore("test.dump.enc")
            compose.assert_called_once_with("up", "-d", "--wait", "--wait-timeout", "120", "db")
            sql.assert_called_once()

    def test_failed_readiness_stops_before_sql(self):
        from subprocess import CalledProcessError

        error = CalledProcessError(1, ["docker", "compose"], stderr=b"database is unhealthy")
        with (
            patch.object(restore.agent, "verify_backup"),
            patch.object(restore, "compose", side_effect=error),
            patch.object(restore, "local_psql") as sql,
        ):
            with self.assertRaisesRegex(RuntimeError, "database is unhealthy"):
                restore.restore("test.dump.enc")
            sql.assert_not_called()


if __name__ == "__main__":
    unittest.main()
