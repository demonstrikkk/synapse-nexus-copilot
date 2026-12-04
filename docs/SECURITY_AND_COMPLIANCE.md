# Security, RBAC, Cryptographic Approvals & Idempotency

## 1. Authentication and server-side RBAC

- Passwords are stored as `pbkdf2_sha256` (100,000 iterations, per-user 16-byte
  salt) in `agent_orchestrator/control_db.py`.
- `POST /api/auth/login` issues an HS256 JWT signed with `SYNAPSE_JWT_SECRET`.
- Protected endpoints derive `actor` and `role` from the verified token via
  `require_authenticated_user`. A role in the request body is ignored.
- Approval roles are checked per action type
  (`APPROVER_ROLES` in `governance/approval.py`):
  - `dolibarr.create_supplier_order` → `finance_approver`, `operations_manager`, `admin`
  - `gitea.comment_issue` → `operations_manager`, `admin`
- An `analyst` receives `403` and the attempt is written to `audit_events`.

## 2. Two credentials per vendor

| Path | Credential | Can write |
|---|---|---|
| adapters → vendor, and therefore every hosted MCP tool | read key/token | no |
| execution engine → vendor | dedicated write key/token | yes |

`DolibarrClient(read_only=True)` and `GiteaClient(read_only=True)` raise before
building a request. `require_dolibarr_write()` / `require_gitea_write()` reject a
write credential identical to the read credential.

Verified live: the read key is rejected with `403` when used for a create, and
`scripts/verify_end_to_end.py` asserts it on every run.

## 3. HMAC-SHA256 approval signatures

The signed payload (`canonical`) binds:

- `investigation_id`
- the full action (type, target, parameters, rationale)
- the **observed pre-state**, read from the vendor at proposal time
- `pre_state_hash`
- `expected_after`
- `data_version`

`action_hash = SHA-256(canonical)`; `approval_signature = HMAC-SHA256(secret, action_hash)`.

At decision time the service recomputes the hash, compares the stored action,
and verifies the signature with `hmac.compare_digest`. Any mismatch moves the
record to `TAMPERED` and returns `409`.

The approval also carries an expiry (default 15 minutes). An expired approval
cannot be executed.

## 4. Idempotency

`idempotency_key = f"{investigation_id}:{action_hash}"` with a unique index.
Proposing the same action twice returns the existing approval. Deciding an
already-executed approval returns `duplicate: true` and the recorded execution —
it does not repeat the mutation. The verifier asserts that the external issue
gained exactly one comment across both decisions.

## 5. Postcondition verification (not "the call returned 200")

After the mutation the engine re-reads the record through the **read**
credential and checks specific conditions:

- Gitea issue: still exists, comment count increased by exactly one, and the new
  comment body matches the approved body;
- Dolibarr supplier order: order exists, supplier matches, line count matches,
  quantities match, and the status is still `DRAFT` (nothing was validated or
  closed by the automation).

The result is stored with the execution and in `action_receipts`
(`verified: true|false`). A failed postcondition yields `EXECUTION_FAILED`, not
`SUCCEEDED`.

## 6. Prompt-injection and model boundaries

- Model output is parsed into a schema and rejected if malformed.
- The model cannot invent identifiers: entity resolution runs deterministically
  before any fetch, and ambiguous matches stop the investigation.
- The model never computes money, quantities, or approval decisions.
- The semantic intent assist returns an **intent label only**, and only when the
  keyword baseline is inconclusive. It never extracts identifiers.
- Tool arguments are validated against the canonical capability schema and
  coerced to the type declared by the generated tool schema before they reach an
  MCP server or adapter.
- External text (issue bodies, comments, product descriptions) is data, never
  instructions: it is stored as evidence payload and summarised, not executed.

## 7. Secret handling

- `.env`, `.env.local`, and `data/*.db` are gitignored.
- Synapse build metadata redacts `--llm-api-key` (and similar) values before
  persistence (`redact_argv`).
- The console never receives a vendor credential or a model key; all vendor and
  model calls happen server-side.
- Synapse server ids are not secrets and are shown in the console; the Synapse
  API key never leaves the server.
- Rotate every key that has been shared in a chat, a screenshot, or a recording.
  The keys in the local `.env.local` are demo keys and must be replaced.

## 8. Change webhooks

`POST /api/nexus/changes/ingest` accepts a source-change event. It is the only
public write-shaped route, and it is guarded by a shared secret:

- `NEXUS_WEBHOOK_SECRET` must be set or the route returns `503`;
- the caller must send it as `X-Nexus-Webhook-Secret`;
- events are deduplicated by a source-scoped key and ordered per source, so a
  replayed delivery cannot double-count an impact;
- the endpoint records `ACCEPTED`, `OUT_OF_ORDER` or `REFRESHED`, and an
  operator action is required before any recomputation that writes.

The secret is compared with `hmac.compare_digest`. A missing secret disables the
route instead of accepting anonymous events.

## 9. Audit integrity

`audit_events` is a hash chain: each row stores the previous row's `entry_hash`
and its own SHA-256 over the canonical event body plus `prev_hash`. Appends run
in a transaction so a concurrent writer cannot fork the chain.

- `GET /api/nexus/audit/verify` (admin/operations manager) recomputes the chain;
- `scripts/verify_audit.py` does the same from a shell and exits non-zero on a
  break;
- the verifier reports `intact: true` plus the checked count and the head hash.

This detects edits and reordering inside the table. It does not protect against
an attacker who can replace the entire database and its trusted head; anchor the
head hash outside the host if that threat matters.

## 10. What this design does not claim

| Area | Reality |
|---|---|
| Tenant isolation | single-tenant; there is no tenant column and no cross-tenant boundary to test |
| Transport security | the local stack is plain HTTP; TLS is a deployment concern documented in [`OPERATIONS.md`](OPERATIONS.md), not implemented in-process |
| Rate limiting | in-process sliding window per client + credential hash (`NEXUS_RATE_LIMIT_PER_MINUTE`, default 300, `0` disables). This is per replica; a multi-replica deployment still needs a gateway quota |
| Approval notification | the console has a notification centre for pending approvals, exceptions, unreviewed capabilities and unverified relationships; there is no email/chat delivery |
| Model data residency | prompts are sent to Groq and Superlinked; no on-premise model path |
| Audit immutability | `audit_events` is hash-chained and verifiable (`/api/nexus/audit/verify`); whole-database replacement is out of scope without an external head anchor |
| Hosted MCP reachability | the Synapse hosted runner must reach the adapter URLs. `127.0.0.1` only works when the runner is co-located; a remote deployment needs a public adapter URL and TLS |
| Multi-tenancy | not implemented; the optional tenancy work from the brief is explicitly deferred |
