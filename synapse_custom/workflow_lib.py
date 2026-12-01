"""
Composable business functions for the Synapse Custom-mode build.

These are deliberately small, typed, read-only functions. The Synapse CLI
composes them into ONE high-level MCP tool ("resolve a delayed shipment")
instead of exposing a dozen granular tools to the agent.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

import requests

ORDERS_BASE = os.environ.get("ORDERS_API_URL", "http://127.0.0.1:8101").rstrip("/")
SUPPORT_BASE = os.environ.get("SUPPORT_API_URL", "http://127.0.0.1:8102").rstrip("/")


def fetch_delayed_shipments() -> Dict[str, Any]:
    """Return all delayed shipments with their impacted orders."""
    resp = requests.get(f"{ORDERS_BASE}/shipments/delayed", timeout=10)
    resp.raise_for_status()
    return resp.json()


def fetch_shipment(shipment_id: str) -> Dict[str, Any]:
    """Return a single shipment and every order carried on it."""
    resp = requests.get(f"{ORDERS_BASE}/shipments/{shipment_id}", timeout=10)
    resp.raise_for_status()
    return resp.json()


def fetch_tickets_for_shipment(shipment_id: str) -> List[Dict[str, Any]]:
    """Return support tickets linked to a shipment."""
    resp = requests.get(f"{SUPPORT_BASE}/tickets", params={"shipment_id": shipment_id}, timeout=10)
    resp.raise_for_status()
    return resp.json().get("tickets", [])


def fetch_sla_policies() -> List[Dict[str, Any]]:
    """Return SLA policy thresholds and delay-credit percentages by tier."""
    resp = requests.get(f"{SUPPORT_BASE}/sla/policies", timeout=10)
    resp.raise_for_status()
    return resp.json().get("policies", [])


def compute_sla_credit(order_amount: float, credit_pct: float) -> float:
    """Compute a deterministic SLA credit for an order amount and policy percentage."""
    return round(float(order_amount) * (float(credit_pct) / 100.0), 2)


def build_sla_mitigation_plan(shipment_id: str) -> Dict[str, Any]:
    """
    READ-ONLY dry run: fetch a delayed shipment, its orders, linked tickets and
    SLA policies, then return a single consolidated mitigation plan with the
    per-order SLA credit exposure. No data is mutated.
    """
    shipment_data = fetch_shipment(shipment_id)
    shipment = shipment_data.get("shipment", {})
    orders = shipment_data.get("orders", [])
    policies = {p["tier"]: p for p in fetch_sla_policies()}
    tickets = fetch_tickets_for_shipment(shipment_id)
    tickets_by_customer: Dict[str, List[Dict[str, Any]]] = {}
    for t in tickets:
        tickets_by_customer.setdefault(t["customer_id"], []).append(t)

    plan = []
    total_exposure = 0.0
    for order in orders:
        policy = policies.get(order.get("tier"), {"delay_credit_pct": 10.0, "auto_escalate_days": 3})
        credit = compute_sla_credit(order.get("total_amount", 0), policy["delay_credit_pct"])
        total_exposure += credit
        plan.append(
            {
                "order_id": order.get("order_id"),
                "customer_id": order.get("customer_id"),
                "customer_name": order.get("customer_name"),
                "tier": order.get("tier"),
                "order_amount": order.get("total_amount"),
                "credit_pct": policy["delay_credit_pct"],
                "credit_amount": credit,
                "linked_tickets": [t["ticket_id"] for t in tickets_by_customer.get(order.get("customer_id"), [])],
                "recommended_action": "ESCALATE_AND_CREDIT" if tickets_by_customer.get(order.get("customer_id")) else "CREATE_PROACTIVE_TICKET_AND_CREDIT",
            }
        )

    return {
        "status": "DRY_RUN",
        "shipment": shipment,
        "impacted_orders": len(plan),
        "total_credit_exposure": round(total_exposure, 2),
        "plan": plan,
        "message": f"Prepared a read-only SLA mitigation plan for {shipment_id} with {len(plan)} impacted orders.",
    }
