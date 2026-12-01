"""
Synapse Custom-Mode Smart Composed MCP Server.
Composes multiple internal ERP + Support Desk functions into high-level,
confirmation-gated workflow tools (Track 2 + Track 3).
"""
import os
import httpx
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP

ORDERS_URL = os.environ.get("ORDERS_API_URL", "http://127.0.0.1:8101").rstrip("/")
SUPPORT_URL = os.environ.get("SUPPORT_API_URL", "http://127.0.0.1:8102").rstrip("/")

mcp = FastMCP("synapse-smart-workflows")


@mcp.tool()
def resolve_delayed_shipment_sla_workflow(
    shipment_id: str,
    confirmed: bool = False,
    approved_by: str = "ops-director",
) -> dict:
    """
    One smart composed tool that inspects a delayed shipment, joins affected orders & customers,
    checks SLA policies and open support tickets, computes SLA credit exposure, and
    (only when confirmed=True) escalates affected tickets and issues SLA delay credits.
    """
    with httpx.Client(timeout=10.0) as client:
        ship_resp = client.get(f"{ORDERS_URL}/shipments/{shipment_id}")
        if ship_resp.status_code == 404:
            return {"status": "error", "error": f"Shipment {shipment_id} not found"}
        ship_resp.raise_for_status()
        ship_data = ship_resp.json()

        policies_resp = client.get(f"{SUPPORT_URL}/sla/policies")
        policies_resp.raise_for_status()
        policy_map = {p["tier"]: p for p in policies_resp.json()["policies"]}

        tickets_resp = client.get(f"{SUPPORT_URL}/tickets", params={"shipment_id": shipment_id})
        tickets_resp.raise_for_status()
        tickets = tickets_resp.json()["tickets"]
        tickets_by_customer = {}
        for t in tickets:
            tickets_by_customer.setdefault(t["customer_id"], []).append(t)

        shipment = ship_data["shipment"]
        orders = ship_data["orders"]
        planned_actions = []
        total_credit_exposure = 0.0

        for order in orders:
            tier = order["tier"]
            policy = policy_map.get(tier, {"delay_credit_pct": 5.0, "auto_escalate_days": 3})
            credit_pct = policy["delay_credit_pct"]
            credit_amt = round(order["total_amount"] * (credit_pct / 100.0), 2)
            total_credit_exposure += credit_amt
            cust_tickets = tickets_by_customer.get(order["customer_id"], [])
            open_tickets = [t for t in cust_tickets if t["status"] != "RESOLVED"]

            planned_actions.append(
                {
                    "customer_id": order["customer_id"],
                    "customer_name": order["customer_name"],
                    "tier": tier,
                    "order_id": order["order_id"],
                    "order_amount": order["total_amount"],
                    "credit_pct": credit_pct,
                    "credit_amount": credit_amt,
                    "linked_tickets": [t["ticket_id"] for t in open_tickets],
                    "action": "ESCALATE_AND_CREDIT" if open_tickets else "CREATE_PROACTIVE_TICKET_AND_CREDIT",
                }
            )

        if not confirmed:
            return {
                "status": "CONFIRMATION_REQUIRED",
                "mode": "dry_run",
                "shipment": shipment,
                "total_credit_exposure": round(total_credit_exposure, 2),
                "planned_actions": planned_actions,
                "message": (
                    f"Dry-run complete for {shipment_id} ({len(planned_actions)} impacted orders, "
                    f"${total_credit_exposure:,.2f} SLA credit exposure). Re-run with confirmed=True to execute."
                ),
            }

        executed = []
        for act in planned_actions:
            ticket_id = act["linked_tickets"][0] if act["linked_tickets"] else None
            if not ticket_id:
                new_t = client.post(
                    f"{SUPPORT_URL}/tickets",
                    json={
                        "customer_id": act["customer_id"],
                        "customer_name": act["customer_name"],
                        "order_id": act["order_id"],
                        "shipment_id": shipment_id,
                        "subject": f"Proactive SLA alert: {shipment_id} delayed ({shipment.get('delay_reason')})",
                        "priority": "P1_CRITICAL",
                        "sla_breach_risk": "HIGH",
                    },
                )
                new_t.raise_for_status()
                ticket_id = new_t.json()["ticket"]["ticket_id"]

            esc = client.post(
                f"{SUPPORT_URL}/tickets/{ticket_id}/escalate",
                json={
                    "reason": f"Auto-escalated via Synapse Smart Workflow for delayed shipment {shipment_id}",
                    "escalated_by": approved_by,
                },
            )
            esc.raise_for_status()

            crd = client.post(
                f"{SUPPORT_URL}/sla/credits",
                json={
                    "ticket_id": ticket_id,
                    "customer_id": act["customer_id"],
                    "order_id": act["order_id"],
                    "credit_pct": act["credit_pct"],
                    "credit_amount": act["credit_amount"],
                    "reason": f"SLA delay compensation for {shipment_id} ({shipment['eta_days_late']}d late)",
                    "approved_by": approved_by,
                    "idempotency_key": f"IDEM-CRD-{shipment_id}-{act['order_id']}",
                },
            )
            crd.raise_for_status()
            executed.append(
                {
                    "customer_name": act["customer_name"],
                    "ticket_id": ticket_id,
                    "credit": crd.json()["credit"],
                }
            )

        return {
            "status": "EXECUTED",
            "shipment_id": shipment_id,
            "total_credit_issued": round(total_credit_exposure, 2),
            "executed_actions": executed,
        }


@mcp.tool()
def restock_critical_inventory_workflow(
    confirmed: bool = False,
    created_by: str = "synapse-agent",
) -> dict:
    """
    One smart composed tool that scans all low-stock SKUs, computes optimal replenishment
    quantities & supplier costs, and (only when confirmed=True) submits all purchase reorders.
    """
    with httpx.Client(timeout=10.0) as client:
        low_resp = client.get(f"{ORDERS_URL}/inventory/low-stock")
        low_resp.raise_for_status()
        items = low_resp.json()["low_stock_items"]

        if not items:
            return {"status": "NO_ACTION_NEEDED", "message": "All SKUs are above reorder_point."}

        total_cost = round(sum(i["estimated_reorder_cost"] for i in items), 2)
        if not confirmed:
            return {
                "status": "CONFIRMATION_REQUIRED",
                "mode": "dry_run",
                "low_stock_count": len(items),
                "total_estimated_cost": total_cost,
                "planned_reorders": [
                    {
                        "sku": i["sku"],
                        "name": i["name"],
                        "current_stock": i["stock_qty"],
                        "reorder_point": i["reorder_point"],
                        "recommended_qty": i["recommended_reorder_qty"],
                        "supplier": i["supplier_name"],
                        "estimated_cost": i["estimated_reorder_cost"],
                    }
                    for i in items
                ],
                "message": f"Found {len(items)} low-stock SKUs totaling ${total_cost:,.2f}. Re-run with confirmed=True to submit POs.",
            }

        submitted = []
        for i in items:
            r = client.post(
                f"{ORDERS_URL}/reorders",
                json={"sku": i["sku"], "qty": i["recommended_reorder_qty"], "created_by": created_by, "idempotency_key": f"IDEM-PO-{i['sku']}-{created_by}"},
            )
            r.raise_for_status()
            submitted.append(r.json()["reorder"])

        return {
            "status": "EXECUTED",
            "submitted_count": len(submitted),
            "total_committed_cost": total_cost,
            "reorders": submitted,
        }


if __name__ == "__main__":
    mcp.run()
