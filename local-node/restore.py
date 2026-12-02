"""Import a verified Perfecta backup into an empty local PostgreSQL node."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "backup-agent"))
import agent  # noqa: E402


def compose(*args, input_data=None):
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, input=input_data,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)


def local_psql(sql):
    return compose("exec", "-T", "db", "sh", "-c",
                   'export PGPASSWORD="$POSTGRES_PASSWORD"; exec psql -X -At -v ON_ERROR_STOP=1 -h 127.0.0.1 -U postgres -d perfecta',
                   input_data=sql.encode("utf-8"))


def archive_chunks(filename):
    path = agent.backup_dir() / filename
    key = agent.key_bytes()
    size = path.stat().st_size
    with path.open("rb") as source:
        if source.read(len(agent.MAGIC)) != agent.MAGIC:
            raise ValueError("Unknown backup format")
        nonce = source.read(12)
        source.seek(-16, os.SEEK_END)
        tag = source.read(16)
        source.seek(len(agent.MAGIC) + 12)
        decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        remaining = size - len(agent.MAGIC) - 12 - 16
        while remaining:
            chunk = source.read(min(1024 * 1024, remaining))
            if not chunk:
                raise ValueError("Truncated backup")
            remaining -= len(chunk)
            yield decryptor.update(chunk)
        decryptor.finalize()


def restore(filename):
    agent.verify_backup(filename)  # Authenticate the whole archive before writing to the DB.
    try:
        compose("up", "-d", "--wait", "--wait-timeout", "120", "db")
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode(errors="replace").strip()
        raise RuntimeError(
            "Local PostgreSQL did not start or become ready; restore was not started. "
            "Run `docker compose logs db` from local-node for database logs."
            + (f"\n{detail}" if detail else "")
        ) from exc
    check = local_psql("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('public','private') AND c.relkind IN ('r','p');\n")
    if int(check.stdout.decode().strip()) != 0:
        raise RuntimeError("Local database already contains Perfecta data; refusing to overwrite it")
    local_psql((ROOT / "bootstrap.sql").read_text(encoding="utf-8"))
    command = ["docker", "compose", "exec", "-T", "db", "sh", "-c",
               'export PGPASSWORD="$POSTGRES_PASSWORD"; exec pg_restore --exit-on-error --single-transaction --clean --if-exists --no-owner --no-acl -h 127.0.0.1 -U postgres -d perfecta']
    process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for chunk in archive_chunks(filename):
            process.stdin.write(chunk)
        process.stdin.close()
        error = process.stderr.read(2000)
        code = process.wait()
        if code:
            raise RuntimeError(f"Restore failed ({code}): {error.decode(errors='replace')}")
    except Exception:
        if process.poll() is None:
            process.kill()
            process.wait()
        raise
    finally:
        process.stderr.close()
    local_psql((ROOT / "grants.sql").read_text(encoding="utf-8"))
    result = local_psql("SELECT count(*) FROM public.accounts;\n")
    compose("up", "-d", "api")
    print("Local Perfecta database restored. Account count:", result.stdout.decode().strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", help="Filename created by backup-agent")
    args = parser.parse_args()
    restore(args.archive)
