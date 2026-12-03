# Demo Script — cross-system operations copilot

Everything below runs against the real stack: Dolibarr 24.0.3, Gitea 28.4.0, two
read-only adapters, two **hosted** Synapse MCP servers, the governed control
plane, and the console.

Start it:

```powershell
.\.venv\Scripts\python.exe run.py
```

Then open http://127.0.0.1:8000/ (product page) or http://127.0.0.1:8000/console.

---

## 0. Sign in

| User | Password | Role | Can approve |
|---|---|---|---|
| `maya.lin` | `ops-manager-2026` | `operations_manager` | Gitea comments |
| `arjun.mehta` | `finance-2026` | `finance_approver` | Dolibarr supplier orders |
| `junior.analyst` | `analyst-2026` | `analyst` | nothing |

Point at the status chips: **Dolibarr**, **Gitea**, **Synapse**. Each is live.

---

## 1. A question that needs both systems

> "Why is the delivery for SO2612-0001 delayed, and is there an open support issue?"

Narrate while it runs:

- intent is classified deterministically, then refined by the model (Groq
  `gpt-oss-120b`, with SIE `DeepSeek-V4.1-Flash` as the fallback);
- the customer is resolved by a verified identifier — no guessing;
- Dolibarr tools read the sales order, its lines, the products, and the stock
  levels;
- Gitea tools read the issues labelled `cust:CU-APEX-001`;
- each evidence row shows its source, freshness, and provenance —
  `synapse_hosted_mcp`, meaning it came through the **Synapse-hosted** MCP server,
  not a direct database read;
- findings are classified: source fact vs derived vs model interpretation;
- the result proposes an action grounded in what was read.

If asked "why not just let the model decide?" — the model never computes the
numbers, never picks the record, and never executes anything.

---

## 2. A second question that needs both systems

> "Escalate issue 1, the rotor order is still unresolved."

Open the proposal. Show:

- the **pre-state** read from Gitea at proposal time;
- the **expected post-state** (one more comment, same body);
- the canonical payload and its HMAC-SHA256 signature;
- the expiry;
- the role required to approve.

---

## 3. Governance pass

1. Sign in as `junior.analyst`, try to approve → **403**. The attempt is audited.
2. Sign back in as `maya.lin`, approve.
3. Show the execution: `SUCCEEDED`, with postcondition checks — the issue still
   exists, the comment count went up by exactly one, and the comment body matches
   the approved body byte for byte.
4. Approve the same record again → idempotent replay, no second comment written.
5. Open **Executions** and show the receipt.

This is the part to slow down on: the issue was **re-read from Gitea** after the
write, not assumed. The verifier asserts the external comment count increased by
exactly one.

---

## 4. Inventory → supplier order

> "Which products are at risk of a stock shortage?"

- stock rows are compared to `seuil_stock_alerte` (the reorder level) stored on
  the Dolibarr **product**, not to a column on the warehouse row;
- exposure is computed deterministically:
  `(2 × reorder level − actual stock) × cost price`;
- the proposal names the supplier from the product's verified supplier price
  record — Meridian `SUPPLIER-MER-001`;
- approve it as `arjun.mehta` (finance) → the supplier order is created in
  Dolibarr, re-read, and verified as a `DRAFT` with the approved supplier, one
  line, and 88 units of `SKU-ROTOR-01`.

Note: `maya.lin` cannot approve a supplier order; that is the role boundary
working. And the read credential cannot create it at all — the engine uses the
dedicated write credential.

---

## 5. Platform views

- **Integrations** — the two hosted builds, the Synapse server ids, the account
  quota (4/10 servers, 412 lines indexed), and the exact tools each hosted server
  exposes.
- **Observability** — investigations, tool calls, executions, failures, and every
  model invocation with provider, model, latency, and status.
- **Exception queue** — open items the control plane is tracking.

---

## 6. Live `synapse build` (optional)

Hosted, through the API key:

```powershell
cd integrations\dolibarr
synapse build --auto --all-endpoints --discover `
  --base-url http://127.0.0.1:8121 --server-name nexus-dolibarr
```

Add a route to `integrations/dolibarr/main.py`, re-run the same command, and the
new endpoint appears as a hosted tool with no orchestration change.

Or press **Build on Synapse** in the console — it runs the same command through
`POST /api/nexus/integrations/{id}/discover` and records the server id.

---

## 7. If someone asks about the data

Say it plainly: the business records are real rows in a real Dolibarr and a real
Gitea. Nothing is seeded into Nexus. `scripts/seed_vendors.py` writes the demo
customers, products, orders, and issues **into the two vendors**, exactly as a
real onboarding would, and is idempotent.

The control database holds only Nexus state — users, investigations, evidence,
approvals, executions, receipts, builds, and tool contracts. It never stores a
copy of a customer, order, issue, or supplier order.
