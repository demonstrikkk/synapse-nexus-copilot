# Operations and production readiness

This document separates what the repository **implements** from what a real
deployment **must provide**. Status claims live in
[MIGRATION_LEDGER.md](MIGRATION_LEDGER.md).

## Process model

- FastAPI app: `agent_orchestrator.main:app`.
- Frontend: static Vite build served by the API from `frontend/dist`.
- Control plane: SQLite at `SYNAPSE_CONTROL_DB_PATH` (default `data/synapse_control.db`).
- Read adapters: `integrations/dolibarr` (`:8121`) and `integrations/gitea` (`:8122`).
- Vendors: Dolibarr and Gitea, pinned in [VENDOR_STACK.md](VENDOR_STACK.md).

Use **one** application process per SQLite file. SQLite WAL supports concurrent
readers, but a single writer is the deployment model. Scale reads by moving the
control plane to PostgreSQL behind the repository layer before running multiple
API replicas.

## Required live environment

```text
NEXUS_MODE=live
NEXUS_ENV=production
SYNAPSE_JWT_SECRET=<32+ random bytes>
SYNAPSE_APPROVAL_SECRET=<32+ random bytes>
NEXUS_WEBHOOK_SECRET=<32+ random bytes>
DOLIBARR_BASE_URL=...
DOLIBARR_API_KEY=...
DOLIBARR_WRITE_API_KEY=...
GITEA_BASE_URL=...
GITEA_TOKEN=...
GITEA_WRITE_TOKEN=...
GITEA_OWNER=...
GITEA_REPO=...
```

Live startup refuses to run without the JWT and approval secrets. Demo seeding is
off unless `NEXUS_DEMO_SEED=true` in development/test.

## Network and TLS

The API itself speaks HTTP. Terminate TLS at a reverse proxy (Caddy, nginx,
Traefik, or a cloud load balancer) and forward to the app on loopback:

```caddyfile
nexus.example.com {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8000
}
```

Requirements:

- HSTS on the public host.
- Request body limits at the proxy.
- The webhook route `/api/nexus/changes/ingest` must be reachable by the vendor
  or by an operator replay tool, and no other route should be public.
- Never expose the SQLite file or `.env.local`.

## Rate limiting

The app enforces an in-process sliding window of
`NEXUS_RATE_LIMIT_PER_MINUTE` (default `300`) per client address and credential.
It returns `429` with `Retry-After`. `0` disables it.

This protects a single process from a runaway browser or retry loop. It is not a
multi-replica quota. Put a gateway-level rate limit in front of any deployment
with more than one API process, and keep the in-process limiter as a second line.

## Webhook ingestion

`POST /api/nexus/changes/ingest` with header `X-Nexus-Webhook-Secret`.

- Deduplication uses `delivery_id` when supplied, otherwise a canonical hash of
  the event. A retry returns `200` with the original event; a new event returns
  `202`.
- Ordering is per `(source_system, source_object_type, source_record_id)`.
  An event whose `occurred_at` is older than the newest stored event is kept and
  marked `OUT_OF_ORDER`; it is never silently reordered.
- `POST /api/nexus/changes/{id}/refresh` recomputes deterministic graph impact
  and requires `admin` or `operations_manager`.

Example:

```bash
curl -X POST https://nexus.example.com/api/nexus/changes/ingest \
  -H "Content-Type: application/json" \
  -H "X-Nexus-Webhook-Secret: $NEXUS_WEBHOOK_SECRET" \
  -d '{
    "source_system": "gitea",
    "source_object_type": "issue",
    "source_record_id": "1",
    "change_type": "updated",
    "occurred_at": "2026-12-04T10:00:00Z",
    "delivery_id": "gitea-delivery-123",
    "payload": {"state": "open"}
  }'
```

## Audit integrity

Every `record_audit` call appends a SHA-256 hash of the previous entry plus its
own canonical fields. Two checks exist:

```bash
python scripts/verify_audit.py
```

or, authenticated as an administrator or operations manager:

```bash
curl -H "Authorization: Bearer $TOKEN" \
  https://nexus.example.com/api/nexus/audit/verify
```

A broken chain returns `intact=false` and the first `broken_at` id. Rows written
before schema v11 have no hash and are counted as `unchained`, not as verified.

The chain proves that the database file was not edited without detection. It does
not protect against an attacker who can rewrite the whole chain; ship the head
hash to append-only external storage if that threat is in scope.

## Backup and restore

```bash
python scripts/backup_control_db.py --out backups --keep 14
```

The script uses SQLite's online backup API, runs `PRAGMA integrity_check` on the
copy, and writes a `.sha256` sidecar. To restore:

1. Stop the API.
2. Verify the sidecar: `sha256sum -c backups/<file>.db.sha256`.
3. Replace `data/synapse_control.db` with the backup.
4. Remove stale `-wal`/`-shm` files.
5. Start the API and run `python scripts/verify_audit.py`.
6. Confirm `/api/nexus/status` and one read-only investigation.

Back up vendor databases separately (MariaDB dump for Dolibarr, Gitea data
directory). Nexus backups do not contain vendor state.

## Credential rotation

Rotate one credential at a time and verify before removing the old value.

1. **JWT secret**: rotating it invalidates every session. Schedule a sign-out
   window, update `SYNAPSE_JWT_SECRET`, restart, confirm operators can sign in.
2. **Approval secret**: pending approvals signed with the old secret become
   invalid. Let them expire or reject them before rotating.
3. **Webhook secret**: update `NEXUS_WEBHOOK_SECRET` and the sender together.
   During the overlap, a sender using the old secret receives `401`.
4. **Vendor read/write tokens**: create a new token in Dolibarr/Gitea, update the
   environment, restart, run `curl /api/nexus/status` and one read-only tool call,
   then revoke the old token.
5. **Operator passwords**: change through the authenticated flow; live mode
   forces a password change for bootstrap accounts.

Never put secrets in a commit, an image layer, a log line, or a Playwright
fixture. `scripts/secret_scan.py` is a guard rail, not a guarantee.

## Health and shutdown

- `GET /health` and `GET /api/health` are public and should be the load-balancer
  probe.
- The app closes the control DB and MCP subprocesses on shutdown. Give the
  process a grace period long enough for an in-flight investigation to finish or
  be recorded as `UNAVAILABLE`.
- A Synapse build that succeeds but is not MCP-ready is reported separately from
  `mcp_ready`; do not treat `status=SUCCEEDED` alone as usable.

## Known limits

- Multi-tenancy is not implemented and is not a current goal.
- The in-process rate limiter is per replica.
- Audit chain verification is local unless the head hash is exported.
- TLS, gateway quotas, container orchestration and off-host backup storage are
  deployment responsibilities.
