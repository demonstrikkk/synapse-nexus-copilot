# Security, RBAC, Cryptographic Approvals & Idempotency

## 1. Authentication & Server-Side RBAC (`agent_orchestrator/auth.py`)
- Passwords are stored using `pbkdf2_sha256` (100,000 iterations + per-user 16-byte salt).
- `POST /api/auth/login` issues an `HS256` signed JWT Bearer token.
- Protected endpoints (`/api/approvals/{id}/decide`, `/api/integrations/routes/{id}/approve`, `/api/systems/tickets`, `/api/automation/sweep`) derive `actor` and `role` strictly from `require_authenticated_user`—never from request-body fields.
- `analyst` roles are blocked (`403 Forbidden`) from approving financial or mutating workflows.

## 2. HMAC-SHA256 Approval Signatures
Every approval record binds `approval_id`, `execution_id`, `workflow_name`, `requested_by`, `action_hash`, `data_version`, `idempotency_key`, and `expires_at` under a server-side HMAC-SHA256 signature (`SYNAPSE_SIGNING_SECRET`). Tampering with any field in SQLite triggers `409 SIGNATURE_INVALID`.

## 3. Mutation-Boundary Idempotency & Stage 7 Verification
- `sla_credits` and `reorders` enforce `idempotency_key TEXT UNIQUE` in SQLite. Timeout retries with the same key return `idempotent_replay: true` without creating duplicate records.
- After executing an approved workflow, `decide_approval()` re-fetches affected tickets via `support-auto:get_ticket_details` to verify `ESCALATED` status and credit persistence.
