# Perfecta backup agent

This is a standalone application for a personal Windows or Linux computer. It is **not** part of the Render service. The computer connects outbound to Supabase and writes an encrypted PostgreSQL dump locally. No incoming internet port is needed.

## Before first use

1. Install Python 3.12 and PostgreSQL client tools (`pg_dump`). Match the client major version to the server's PostgreSQL version or use a newer supported client. Add `pg_dump` to `PATH`.
2. Run `python -m pip install -r requirements.txt` in this directory.
3. Set the variables in `.env.example` as local environment variables. Obtain the database host, user, password and port from the Supabase dashboard. Do not commit or send credentials through chat. The agent does **not** load `.env` automatically.
4. Set `PERFECTA_BACKUP_DIR` to a directory outside Git. Set `PERFECTA_BACKUP_KEY_FILE` to a local key path and run `python agent.py init-key`. Keep a second copy of that key offline. Do not put it in Git or on Render.
5. Run `python agent.py backup`, then `python agent.py verify <generated-file.dump.enc>`.

`pg_dump` includes Perfecta's `public` and `private` schemas: tables, data, and functions accessible to the database role. This is a **portable application backup**, not a whole-Supabase-project backup. It does not include Supabase-managed Auth, Storage, Realtime, dashboard settings, Render secrets, or platform-managed roles/configuration. Keep separate copies of those if used. `--no-owner --no-acl` makes the archive easier to restore elsewhere but does not preserve ownership and grants. The separate `local-node` directory contains the independent database and API service.

## Local API for future admin integration

Set a unique `PERFECTA_AGENT_TOKEN` of at least 32 characters, then run `python agent.py serve`:

- `GET /health` — readiness and busy status
- `GET /backups` — local backup manifests
- `POST /backups` — trigger one backup; concurrent requests cannot start duplicate dumps

All requests require `Authorization: Bearer <token>`. The server binds only to `127.0.0.1:8765`. **Do not expose it with router port forwarding or a public tunnel.** The current Perfecta admin page cannot reach this local API from Render. A future outbound job channel, with per-device registration and authentication, is required for an admin-page button and multiple laptops.

## Recovery scope

The encrypted archive can be verified by `agent.py verify`. A real restore should also be tested periodically on an isolated PostgreSQL instance with `pg_restore` and the required Supabase extensions/roles. Do not restore over the live database. Keep the key and an additional copy of each backup on a separate medium; a single laptop disk is not enough protection.
