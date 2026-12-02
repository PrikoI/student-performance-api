"""Standalone, local-only encrypted PostgreSQL backup agent for Perfecta."""

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


MAGIC = b"PERFECTA-BACKUP-1\n"
LOCK = threading.Lock()


def backup_dir():
    path = Path(os.environ.get("PERFECTA_BACKUP_DIR", "backups")).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def key_bytes():
    path = Path(os.environ.get("PERFECTA_BACKUP_KEY_FILE", "backup.key")).expanduser()
    raw = base64.urlsafe_b64decode(path.read_text(encoding="ascii").strip())
    if len(raw) != 32:
        raise ValueError("Backup key must contain 32 bytes")
    return raw


def database_env():
    required = ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise ValueError("Missing database settings: " + ", ".join(missing))
    env = os.environ.copy()
    if env.get("PGSSLMODE", "require") not in ("require", "verify-ca", "verify-full"):
        raise ValueError("PGSSLMODE must enforce TLS")
    env.setdefault("PGSSLMODE", "require")
    return env


def make_backup():
    if not LOCK.acquire(blocking=False):
        raise RuntimeError("A backup is already running")
    try:
        return _make_backup()
    finally:
        LOCK.release()


def _make_backup():
    env = database_env()
    executable = shutil.which("pg_dump")
    if not executable:
        raise RuntimeError("pg_dump is not installed or not on PATH")
    # Only Perfecta-owned schemas are portable to the independent laptop node.
    # Supabase-managed auth/storage/realtime schemas require separate services.
    command = [executable, "--format=custom", "--no-owner", "--no-acl", "--schema=public", "--schema=private", "--host", env["PGHOST"], "--port", env.get("PGPORT", "5432"), "--username", env["PGUSER"], "--dbname", env["PGDATABASE"]]
    return encrypt_dump(command, env, env["PGHOST"])


def encrypt_dump(command, env, source_host):
    key = key_bytes()
    directory = backup_dir()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"perfecta-{stamp}-{secrets.token_hex(4)}.dump.enc"
    destination = directory / name
    temporary = directory / (name + ".partial")
    nonce = os.urandom(12)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    digest = hashlib.sha256()
    size = 0
    prefix = b""
    stderr_file = tempfile.TemporaryFile()
    process = None
    try:
        with temporary.open("xb") as output:
            output.write(MAGIC + nonce)
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr_file, env=env, stdin=subprocess.DEVNULL)
            while True:
                chunk = process.stdout.read(1024 * 1024)
                if not chunk:
                    break
                if len(prefix) < 5:
                    prefix = (prefix + chunk)[:5]
                digest.update(chunk)
                size += len(chunk)
                output.write(encryptor.update(chunk))
            result = process.wait()
            if result:
                stderr_file.seek(0)
                detail = stderr_file.read(1000).decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"pg_dump failed ({result}): {detail}")
            if prefix != b"PGDMP":
                raise RuntimeError("pg_dump did not produce a custom-format archive")
            output.write(encryptor.finalize())
            output.write(encryptor.tag)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
        manifest = {"file": name, "created_utc": stamp, "source_host": source_host, "format": "pg_dump custom + AES-256-GCM", "plaintext_sha256": digest.hexdigest(), "plaintext_bytes": size}
        manifest_path = destination.with_suffix(destination.suffix + ".json")
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return manifest
    except Exception:
        if process and process.poll() is None:
            process.kill()
            process.wait()
        temporary.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        raise
    finally:
        stderr_file.close()


def verify_backup(filename):
    path = backup_dir() / Path(filename).name
    if not path.is_file() or path.name != filename or not filename.endswith(".dump.enc"):
        raise ValueError("Unknown backup")
    key = key_bytes()
    size = path.stat().st_size
    if size < len(MAGIC) + 12 + 16:
        raise ValueError("Truncated backup")
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as source:
        if source.read(len(MAGIC)) != MAGIC:
            raise ValueError("Unknown backup format")
        nonce = source.read(12)
        source.seek(-16, os.SEEK_END)
        tag = source.read(16)
        source.seek(len(MAGIC) + 12)
        decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        remaining = size - len(MAGIC) - 12 - 16
        while remaining:
            chunk = source.read(min(1024 * 1024, remaining))
            remaining -= len(chunk)
            plain = decryptor.update(chunk)
            digest.update(plain)
            total += len(plain)
        decryptor.finalize()
    manifest = json.loads(path.with_suffix(path.suffix + ".json").read_text(encoding="utf-8"))
    if digest.hexdigest() != manifest["plaintext_sha256"] or total != manifest["plaintext_bytes"]:
        raise ValueError("Backup checksum mismatch")
    return {"file": filename, "verified": True, "plaintext_bytes": total}


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        token = os.environ.get("PERFECTA_AGENT_TOKEN", "")
        provided = self.headers.get("Authorization", "")
        return len(token) >= 32 and hmac.compare_digest(provided, "Bearer " + token)

    def do_GET(self):
        if not self.authorized():
            return self.respond(401, {"error": "Unauthorized"})
        if self.path == "/health":
            return self.respond(200, {"ready": True, "busy": LOCK.locked()})
        if self.path == "/backups":
            entries = []
            for path in sorted(backup_dir().glob("*.dump.enc.json"), reverse=True):
                try:
                    entries.append(json.loads(path.read_text(encoding="utf-8")))
                except (ValueError, OSError):
                    continue
            return self.respond(200, {"backups": entries})
        self.respond(404, {"error": "Not found"})

    def do_POST(self):
        if not self.authorized():
            return self.respond(401, {"error": "Unauthorized"})
        if self.path != "/backups":
            return self.respond(404, {"error": "Not found"})
        try:
            return self.respond(201, make_backup())
        except Exception as exc:
            return self.respond(503, {"error": str(exc)})


def main():
    parser = argparse.ArgumentParser(description="Local Perfecta backup agent")
    parser.add_argument("command", choices=("init-key", "backup", "verify", "serve"))
    parser.add_argument("filename", nargs="?")
    args = parser.parse_args()
    if args.command == "init-key":
        path = Path(os.environ.get("PERFECTA_BACKUP_KEY_FILE", "backup.key")).expanduser()
        with path.open("x", encoding="ascii") as output:
            output.write(base64.urlsafe_b64encode(os.urandom(32)).decode("ascii") + "\n")
        print(f"Created key: {path}. Store a separate offline copy; losing it makes backups unreadable.")
    elif args.command == "backup":
        print(json.dumps(make_backup(), indent=2))
    elif args.command == "verify":
        if not args.filename:
            parser.error("verify needs a backup filename")
        print(json.dumps(verify_backup(args.filename), indent=2))
    else:
        if len(os.environ.get("PERFECTA_AGENT_TOKEN", "")) < 32:
            parser.error("PERFECTA_AGENT_TOKEN must be at least 32 characters")
        server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
        print("Backup agent listening on 127.0.0.1:8765")
        server.serve_forever()


if __name__ == "__main__":
    main()
