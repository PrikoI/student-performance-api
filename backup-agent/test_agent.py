import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent


class BackupAgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.key = root / "backup.key"
        self.key.write_text(base64.urlsafe_b64encode(os.urandom(32)).decode(), encoding="ascii")
        self.dump = root / "pg_dump"
        self.dump.write_text("#!/usr/bin/env python3\nimport sys\nsys.stdout.buffer.write(b'PGDMP' + b'test archive' * 100)\n", encoding="utf-8")
        self.env = patch.dict(os.environ, {
            "PGHOST": "test.example", "PGDATABASE": "postgres", "PGUSER": "postgres",
            "PGPASSWORD": "test-only", "PGSSLMODE": "require",
            "PERFECTA_BACKUP_KEY_FILE": str(self.key),
            "PERFECTA_BACKUP_DIR": str(root / "backups"),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.which = patch.object(agent.shutil, "which", return_value="fake-pg-dump")
        self.which.start()
        self.addCleanup(self.which.stop)

    def test_backup_encrypts_and_verifies(self):
        with patch.object(agent.subprocess, "Popen") as popen:
            process = popen.return_value
            from io import BytesIO
            process.stdout = BytesIO(b"PGDMP" + b"test archive" * 100)
            process.wait.return_value = 0
            process.poll.return_value = 0
            result = agent.make_backup()
        path = Path(os.environ["PERFECTA_BACKUP_DIR"]) / result["file"]
        self.assertTrue(path.exists())
        self.assertNotIn(b"test archive", path.read_bytes())
        self.assertTrue(agent.verify_backup(result["file"])["verified"])
        self.assertEqual(json.loads(path.with_suffix(path.suffix + ".json").read_text())["file"], result["file"])
        self.assertEqual(list(path.parent.glob("*.partial")), [])

    def test_tamper_is_rejected(self):
        with patch.object(agent.subprocess, "Popen") as popen:
            from io import BytesIO
            popen.return_value.stdout = BytesIO(b"PGDMPtest")
            popen.return_value.wait.return_value = 0
            popen.return_value.poll.return_value = 0
            result = agent.make_backup()
        path = Path(os.environ["PERFECTA_BACKUP_DIR"]) / result["file"]
        raw = bytearray(path.read_bytes())
        raw[-20] ^= 1
        path.write_bytes(raw)
        with self.assertRaises(Exception):
            agent.verify_backup(result["file"])

    def test_rejects_insecure_connection(self):
        with patch.dict(os.environ, {"PGSSLMODE": "disable"}):
            with self.assertRaises(ValueError):
                agent.database_env()

    def test_dump_failure_leaves_no_backup(self):
        with patch.object(agent.subprocess, "Popen") as popen:
            from io import BytesIO
            popen.return_value.stdout = BytesIO(b"")
            popen.return_value.wait.return_value = 1
            popen.return_value.poll.return_value = 1
            with self.assertRaises(RuntimeError):
                agent.make_backup()
        self.assertEqual(list(Path(os.environ["PERFECTA_BACKUP_DIR"]).iterdir()), [])

    def test_local_api_requires_token(self):
        with patch.dict(os.environ, {"PERFECTA_AGENT_TOKEN": "a" * 40}):
            handler = object.__new__(agent.Handler)
            handler.path = "/health"
            handler.headers = {}
            with patch.object(handler, "respond") as respond:
                handler.do_GET()
                respond.assert_called_once_with(401, {"error": "Unauthorized"})
            handler.headers = {"Authorization": "Bearer " + "a" * 40}
            with patch.object(handler, "respond") as respond:
                handler.do_GET()
                self.assertEqual(respond.call_args.args[0], 200)
                self.assertTrue(respond.call_args.args[1]["ready"])


if __name__ == "__main__":
    unittest.main()
