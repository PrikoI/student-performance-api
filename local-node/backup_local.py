"""Encrypted backup of the independent local PostgreSQL node."""

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "backup-agent"))
import agent  # noqa: E402


def main():
    if not shutil.which("docker"):
        raise RuntimeError("Docker is not installed or not on PATH")
    if not agent.LOCK.acquire(blocking=False):
        raise RuntimeError("A backup is already running")
    try:
        command = ["docker", "compose", "-f", str(ROOT / "compose.yaml"), "exec", "-T", "db", "sh", "-c",
                   'export PGPASSWORD="$POSTGRES_PASSWORD"; exec pg_dump --format=custom --no-owner --no-acl --schema=public --schema=private -h 127.0.0.1 -U postgres -d perfecta']
        result = agent.encrypt_dump(command, os.environ.copy(), "local-node")
        print(json.dumps(result, indent=2))
    finally:
        agent.LOCK.release()


if __name__ == "__main__":
    main()
