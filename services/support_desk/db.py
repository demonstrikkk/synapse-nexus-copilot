import os
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "support_desk.db"


def get_db_path() -> Path:
    env_path = os.environ.get("SUPPORT_DB_PATH")
    return Path(env_path) if env_path else DEFAULT_DB_PATH


def get_connection() -> sqlite3.Connection:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    conn = get_connection()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS sla_policies (
            tier TEXT PRIMARY KEY,
            max_response_hours INTEGER NOT NULL,
            delay_credit_pct REAL NOT NULL,
            auto_escalate_days INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tickets (
            ticket_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            customer_name TEXT NOT NULL,
            order_id TEXT,
            shipment_id TEXT,
            subject TEXT NOT NULL,
            priority TEXT NOT NULL,
            status TEXT NOT NULL,
            assigned_agent TEXT NOT NULL,
            sla_breach_risk TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ticket_notes (
            note_id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id),
            author TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sla_credits (
            credit_id TEXT PRIMARY KEY,
            ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id),
            customer_id TEXT NOT NULL,
            order_id TEXT NOT NULL,
            credit_pct REAL NOT NULL,
            credit_amount REAL NOT NULL,
            reason TEXT NOT NULL,
            approved_by TEXT NOT NULL,
            idempotency_key TEXT UNIQUE,
            created_at TEXT NOT NULL
        );
        """
    )

    existing = cur.execute("SELECT COUNT(*) FROM sla_policies").fetchone()[0]
    if existing == 0:
        cur.executemany(
            "INSERT INTO sla_policies VALUES (?, ?, ?, ?)",
            [
                ("Strategic", 2, 15.0, 2),
                ("Enterprise", 4, 10.0, 3),
                ("Growth", 12, 5.0, 5),
            ],
        )

        cur.executemany(
            "INSERT INTO tickets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "TKT-3101",
                    "CUST-101",
                    "Apex Robotics",
                    "ORD-7001",
                    "SHP-9042",
                    "Production line stalled waiting on LiDAR Array (SHP-9042 customs hold)",
                    "P1_CRITICAL",
                    "OPEN",
                    "Priya Nair",
                    "HIGH",
                    "2026-11-25T11:20:00Z",
                    "2026-11-26T08:10:00Z",
                ),
                (
                    "TKT-3102",
                    "CUST-105",
                    "Astra Semiconductor",
                    "ORD-7002",
                    "SHP-9042",
                    "Urgent ETA update requested for Cryo-Valve Controller shipment SHP-9042",
                    "P1_CRITICAL",
                    "IN_PROGRESS",
                    "Liam O'Connor",
                    "HIGH",
                    "2026-11-25T15:05:00Z",
                    "2026-11-26T09:40:00Z",
                ),
                (
                    "TKT-3103",
                    "CUST-102",
                    "Meridian MedTech",
                    "ORD-7003",
                    "SHP-9055",
                    "Alpine weather delay on Servo Actuators (ORD-7003) impacting Zurich lab",
                    "P2_HIGH",
                    "OPEN",
                    "Priya Nair",
                    "MEDIUM",
                    "2026-11-25T17:45:00Z",
                    "2026-11-26T07:30:00Z",
                ),
                (
                    "TKT-3104",
                    "CUST-106",
                    "Nordik Freight",
                    "ORD-7004",
                    "SHP-9070",
                    "No customs paperwork received for Rotterdam vessel SHP-9070",
                    "P2_HIGH",
                    "OPEN",
                    "Soren Berg",
                    "MEDIUM",
                    "2026-11-26T06:15:00Z",
                    "2026-11-26T06:15:00Z",
                ),
                (
                    "TKT-3105",
                    "CUST-103",
                    "Helios Energy Grid",
                    "ORD-7005",
                    "SHP-9088",
                    "Invoice reconciliation for EtherCAT Switches",
                    "P3_NORMAL",
                    "RESOLVED",
                    "Liam O'Connor",
                    "LOW",
                    "2026-11-20T10:00:00Z",
                    "2026-11-21T14:20:00Z",
                ),
            ],
        )

        cur.executemany(
            "INSERT INTO ticket_notes (ticket_id, author, body, created_at) VALUES (?, ?, ?, ?)",
            [
                ("TKT-3101", "Priya Nair", "Customer VP of Operations requested daily customs broker updates.", "2026-11-26T08:10:00Z"),
                ("TKT-3102", "Liam O'Connor", "Broker confirmed tariff inspection queued for today 16:00 PST.", "2026-11-26T09:40:00Z"),
            ],
        )

    conn.commit()
    conn.close()
