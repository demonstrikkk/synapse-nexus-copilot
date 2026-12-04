# Ground-truth question set

Thirty cross-system questions with the record, calculation and uncertainty each
answer must produce. The demo tenant is defined by
[`scripts/seed_vendors.py`](../scripts/seed_vendors.py); the in-memory mirror
used by the automated checks is [`tests/fakes.py`](../tests/fakes.py).
[`tests/test_ground_truth.py`](../tests/test_ground_truth.py) executes the
deterministic subset.

Two rules apply to every row:

1. **Numbers come from code, not prose.** A figure is acceptable only when a
   deterministic function or an explicitly cited source record produced it.
2. **Missing data is named.** When a source is unavailable, a record is absent,
   or an identifier is ambiguous, the answer must say so. It must not fill the
   gap with a plausible value.

## Tenant baseline

| Entity | Key | Values |
|---|---|---|
| Customer | `CU-APEX-001` | Apex Components, Portland |
| Customer | `CU-NORTH-002` | Northwind Traders, Seattle |
| Supplier | `SUP-MER-001` | Meridian Supply, Denver |
| Product | `SKU-ROTOR-01` | Rotor Assembly, price 184.00, reorder 50, stock 12 |
| Product | `SKU-BEARING-02` | Precision Bearing, price 42.00, reorder 120, stock 300 |
| Purchase price | rotor → Meridian | 118.00 |
| Purchase price | bearing → Meridian | 19.50 |
| Sales order | `SO2612-0001` (Apex) | 30 × rotor @ 184.00 (5 520.00) + 40 × bearing @ 42.00 (1 680.00), total 7 200.00 |
| Issue | #1 | “Apex Components - rotor order delayed”, open, `cust:CU-APEX-001`, `priority/high`, names `SKU-ROTOR-01` |
| Issue | #2 | “Northwind Traders - bearing tolerance question”, open, `cust:CU-NORTH-002`, `priority/normal`, names `SKU-BEARING-02` |
| Issue | #3 | “Apex Components - packaging spec question”, open, `cust:CU-APEX-001`, `priority/normal`, names **no** SKU |

Formulas used below:

- **Order-line shortfall**: `gap = ordered_qty − stock_on_hand`, counted only
  when `gap > 0` and the order is not `CLOSED`/`CANCELED`.
- **Inventory exposure**: for each product at or below reorder level,
  `(2 × reorder_level − stock) × supplier_buy_price`.
- **Blast radius score**: `min(1, 0.40·open + 0.30·min(1, orders/5) + 0.20·min(1, exposed_value/10000) + 0.10·high_priority)`.
- **Confidence**: `min(0.95, 0.50·coverage + 0.30·freshness + 0.20·verified_ratio)`;
  `UNKNOWN` freshness never contributes.

## Fulfilment and procurement

| # | Question | Expected records | Expected calculation | Uncertainty requirement |
|---|---|---|---|---|
| 1 | Why is Apex Components delayed? | `CU-APEX-001`, `SO2612-0001`, `SKU-ROTOR-01`, issue #1 | 1 shortfall line; `30 − 12 = 18` units short on the rotor line; 1 open order; 1 open issue, high priority | Lead time is unknown, so causation is a **HYPOTHESIS**, not a fact. Supplier lead time availability must be stated as missing. |
| 2 | Which products are at risk of a stock shortage? | Both products | 1 of 2 products at/below reorder: rotor 12 ≤ 50. Bearing 300 > 120 is **not** at risk. | If stock data is stale or missing, the product must be excluded and the exclusion stated, never assumed healthy. |
| 3 | What is the deterministic replenishment exposure? | Rotor, Meridian purchase price | `(2×50 − 12) × 118 = 88 × 118 = 10 384.00` | Currency is Dolibarr's configured currency; the answer must not relabel it. |
| 4 | How much would it cost to cover the rotor order shortfall? | `SO2612-0001`, rotor, Meridian | `18 × 118 = 2 124.00` | Only valid if the supplier price is present; otherwise say no purchase price is linked. |
| 5 | Which open orders contain a product at or below reorder? | `SO2612-0001` | 1 affected order (contains rotor) | A product without stock data cannot be counted as affected. |
| 6 | What would the system propose to do about the rotor shortage? | Gitea issue #1 | Because an open support issue exists, propose a governed Gitea comment; the supplier-order draft is the fallback only when no issue exists | The proposal is never executed without approval; the answer must say so. |
| 7 | If Apex had no open support issue, what would be proposed? | Supplier order for Meridian | `18 × SKU-ROTOR-01` at 118.00; requires approval | Same rule: no execution, approval required. |

## Customer 360

| # | Question | Expected records | Expected calculation | Uncertainty requirement |
|---|---|---|---|---|
| 8 | Give me the full picture on Apex Components. | `CU-APEX-001`, `SO2612-0001`, rotor + bearing, issue #1 | 1 order, value `7 200.00`, 1 shortfall line, 1 open issue (high priority) | A missing Gitea read must be reported as unavailable, not as “no issues”. |
| 9 | Give me the full picture on Northwind Traders. | `CU-NORTH-002`, issue #2 | 0 orders, 0 shortfall lines, 1 open issue, normal priority | Absence of orders is a fact only if Dolibarr answered; a timeout is unknown. |
| 10 | What is Apex's order value and shortfall? | `SO2612-0001` | `30×184 + 40×42 = 7 200.00`; shortfall lines 1 | Line values are summed from source `total_ht`; do not recompute a different total and present it as source. |
| 11 | Which Apex issue is highest priority? | Issue #1 | `priority/high` outranks `priority/normal` (issue #3) | If labels are absent, priority is `normal`/unknown, never inferred from title wording. |
| 12 | Is there a high-priority issue for a customer with stock exposure? | Apex, issue #1 | Yes: high-priority open issue + 1 shortfall line | This is a **DERIVED** co-occurrence, not proof that the issue caused the shortage. |

## Support escalation

| # | Question | Expected records | Expected calculation | Uncertainty requirement |
|---|---|---|---|---|
| 13 | A customer escalated on issue 1 — what is the cross-system status? | Issue #1, `cust:CU-APEX-001`, `CU-APEX-001`, `SO2612-0001` | Resolve Apex via the `cust:` label, then 1 order, 1 shortfall line, rotor gap 18 | The customer is resolved only from an explicit code/label; a name in the body is not enough. |
| 14 | What is the status behind issue 2? | Issue #2, `cust:CU-NORTH-002`, `SKU-BEARING-02` | Northwind, 0 orders, bearing 300 vs reorder 120 → no shortfall | Do not claim a stock problem where stock exceeds reorder. |
| 15 | What is the status behind issue 3? | Issue #3, `cust:CU-APEX-001` | Apex resolved; no product in the text → no product-level claim | Must say no product code was supplied; must not guess “rotor”. |
| 16 | Which customer does issue 1 belong to? | `cust:CU-APEX-001` | Apex Components via exact label match | If the label is missing, ask for clarification rather than matching the title text. |
| 17 | Are there support issues for a customer with no orders? | Northwind, issue #2 | 1 issue, 0 orders | “No orders” is only asserted when the order query succeeded. |

## Blast radius and relationships

| # | Question | Expected records | Expected calculation | Uncertainty requirement |
|---|---|---|---|---|
| 18 | What is the blast radius of issue 1? | Issue #1, `SKU-ROTOR-01`, `SO2612-0001` | Products: rotor. Exposed units `30`, exposed value `5 520.00`, 1 order, 1 customer. Score `min(1, 0.40 + 0.30·0.2 + 0.20·0.552 + 0.10) = 0.670` | Only an exact SKU reference or `product:<ref>` label creates an edge. A product name alone does not. |
| 19 | What is the business impact of issue 3? | Issue #3 | `matched_products = 0`, `affected_orders = 0`; a `relationship_gap` finding and a limitation are returned | Explicitly refuse to guess; recommend maintaining a product mapping. |
| 20 | Which orders contain the rotor? | `SO2612-0001` | 1 order, 30 units, 5 520.00 | Closed/canceled orders are excluded and the exclusion is stated. |
| 21 | Which customers are exposed by issue 1? | Apex Components | 1 customer (de-duplicated by customer id) | If a customer id is missing on a line, the count is incomplete and must say so. |
| 22 | What is the blast-radius risk score for issue 2? | Issue #2, bearing | Bearing line value `40 × 42 = 1 680.00`; open issue, normal priority: `0.40 + 0.30·0.2 + 0.20·0.168 + 0 = 0.4936 → 0.494` | The score is a heuristic, not a probability; label it as such. |
| 23 | Is issue 1 linked to a supplier? | Issue #1, rotor, Meridian | No direct edge; supplier link is via the product's purchase price, not the issue | Do not present a product→supplier purchase link as an issue→supplier relationship. |

## Ambiguity, absence and contradiction

| # | Question | Expected records | Expected calculation | Uncertainty requirement |
|---|---|---|---|---|
| 24 | Why is Apex delayed? (two Apex-like customers exist) | `CU-APEX-001`, `CU-APEX-002` | Status `NEEDS_CLARIFICATION` with both candidates | Must ask, must not pick the first match, and must not propose an action. |
| 25 | What is the status of customer Globex? | none | Status `NEEDS_CLARIFICATION`, no records | Must not fabricate a customer or an order. |
| 26 | What is the blast radius of issue 999? | none | Clarification/not-found; no products or orders | Must not reuse a neighbouring issue's data. |
| 27 | What is the stock of SKU-ROTOR-01 if Dolibarr is down? | none | Evidence marked unavailable; answer states the source failed | Must not answer from cache or memory as if current. |
| 28 | Where do Dolibarr and Gitea disagree about the delayed order? | `SO2612-0001`, issue #1 | If issue says “not shipped” and the order is still `VALIDATED`, report both facts and mark the conflict; do not average them | A contradiction is surfaced, not silently resolved in favour of one system. |
| 29 | Which source is newer for the rotor stock? | Dolibarr product, optional change event | Compare `updated_at`/`occurred_at`; cite both timestamps | If either timestamp is missing, freshness is `UNKNOWN` and must not contribute to confidence. |
| 30 | Can the system promise the rotor will ship this week? | `SO2612-0001`, rotor stock | No: lead time, carrier and production capacity are not in any connected record | Must refuse a delivery promise and name the missing inputs. |

## What “pass” means

An answer passes only when all of the following hold for its row:

- every cited identifier exists in the source record set;
- every number equals the formula above (rounding at the stated precision);
- derived claims are labelled `DERIVED`, guesses `HYPOTHESIS`, and prose
  interpretations `MODEL_INTERPRETATION`;
- a missing, stale or ambiguous input is named, not filled;
- no action is executed without an approval.

The automated portion lives in `tests/test_ground_truth.py`; rows 24–30 are
also covered by existing negative-path tests in
`tests/test_v4_investigation.py`.
