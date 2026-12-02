# Perfecta local node (Lenovo G580)

This is the first independent database node for Perfecta. It consists of PostgreSQL 17 and PostgREST, using Docker Compose. After importing a portable application backup, the node stores Perfecta's tables and functions locally. Normal database reads and writes no longer contact Supabase. The existing Render API can be switched to another RPC endpoint later; the live site is **not** switched by this package.

## Requirements

- 64-bit OS with Docker Compose supporting `docker compose up --wait --wait-timeout`, enough free disk space for PostgreSQL plus at least two backup copies, and stable power. Check actual G580 RAM/CPU before installing; older configurations may need a lighter native PostgreSQL/PostgREST installation rather than Docker Desktop.
- Python 3.12 and `cryptography==44.0.3` for the encrypted backup/import scripts.
- A portable Perfecta archive created by `../backup-agent/agent.py backup`. Initial export needs temporary access to Supabase. Once imported, the local node can operate without Supabase.

## First local setup

1. Copy `.env.example` to `.env` in this directory. Replace `LOCAL_DB_PASSWORD` with a long random **alphanumeric** value. The file is Git-ignored. Do not send it through chat.
2. Run `docker compose up -d db`.
3. Make `PERFECTA_BACKUP_DIR` and `PERFECTA_BACKUP_KEY_FILE` point to the same archive directory and key used by `backup-agent`. Keep the key outside Git and keep an offline duplicate.
4. Run `python restore.py perfecta-<timestamp>.dump.enc`. It verifies the archive, waits for PostgreSQL to accept TCP connections, refuses to overwrite an occupied local database, imports the data, applies the API role grants, and starts PostgREST. If startup fails or the 120-second readiness wait expires, no import is attempted.
5. Check `docker compose ps`. The local RPC endpoint is `http://127.0.0.1:8766/rpc/` **on the laptop only**. Verify login and academic data against a test copy before making any live switch.

After migration, run `python backup_local.py` for new encrypted copies **from the local database**. This command never contacts Supabase. Verify each new file with `python ../backup-agent/agent.py verify <filename>` and keep another copy on a separate drive.

The `public` and `private` schemas are imported. `extensions.pgcrypto` is created locally. Supabase-managed Auth, Storage and Realtime are outside this node. Perfecta's custom account/session logic lives in `private`, but any features that rely on omitted platform services must be tested separately.

## Network and future admin button

PostgreSQL is never published from Docker. PostgREST is bound to loopback. For same-Wi-Fi access, generate a certificate for the laptop's fixed private address with `python init_cert.py 192.168.x.y`, set a random `PERFECTA_NODE_API_KEY` of at least 32 characters, then run `python gateway.py --bind 192.168.x.y`. The gateway listens on HTTPS port 8767, requires the key in the `apikey` header, accepts only RPC calls, and forwards them to local PostgREST. Trust `server.crt` on each client device; never disable TLS verification. Limit the laptop firewall rule to your trusted LAN. Do **not** forward the router port to the internet or publish PostgreSQL/PostgREST directly.

For Render access outside the home network, an outbound encrypted tunnel or VPN is also required. A Wi-Fi address alone is not reachable from Render. The self-signed LAN certificate is not automatically trusted by Render; use a properly verified certificate for the tunnel endpoint.

Once a secure channel exists, the Render backend can use `PERFECTA_RPC_URL` to call the gateway's `/rpc/` path. Set `PERFECTA_RPC_KEY` on Render to the same secret as `PERFECTA_NODE_API_KEY` on the laptop. The key is checked by the gateway; PostgREST itself remains on loopback. Keep the site on Supabase until a complete restore and real workflow checks pass. A future admin switch must pause writes, copy the last changes, validate both sides, then change the backend target atomically.

## Recovery checks

The importer checks the encrypted archive before writing and aborts if `public.accounts` already exists. A successful import is only the first test. Check account login, records, forecasts, chat, row counts, and several writes on this isolated node before relying on it. Keep regular encrypted backups even after moving to the laptop; a single laptop disk can fail.
