import os
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "orders_erp.db"


def get_db_path() -> Path:
    env_path = os.environ.get("ORDERS_DB_PATH")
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
        CREATE TABLE IF NOT EXISTS customers (
            customer_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            tier TEXT NOT NULL,
            account_owner TEXT NOT NULL,
            region TEXT NOT NULL,
            contract_value REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS inventory (
            sku TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            warehouse TEXT NOT NULL,
            stock_qty INTEGER NOT NULL,
            reorder_point INTEGER NOT NULL,
            unit_cost REAL NOT NULL,
            supplier_name TEXT NOT NULL,
            lead_time_days INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS shipments (
            shipment_id TEXT PRIMARY KEY,
            carrier TEXT NOT NULL,
            origin TEXT NOT NULL,
            destination TEXT NOT NULL,
            status TEXT NOT NULL,
            delay_reason TEXT,
            eta_days_late INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS orders (
            order_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customers(customer_id),
            sku TEXT NOT NULL REFERENCES inventory(sku),
            qty INTEGER NOT NULL,
            total_amount REAL NOT NULL,
            shipment_id TEXT REFERENCES shipments(shipment_id),
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS reorders (
            reorder_id TEXT PRIMARY KEY,
            sku TEXT NOT NULL REFERENCES inventory(sku),
            qty INTEGER NOT NULL,
            supplier_name TEXT NOT NULL,
            estimated_cost REAL NOT NULL,
            status TEXT NOT NULL,
            created_by TEXT NOT NULL,
            idempotency_key TEXT UNIQUE,
            created_at TEXT NOT NULL
        );
        """
    )

    existing = cur.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    if existing == 0:
        cur.executemany(
            "INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("CUST-101", "Apex Robotics", "Strategic", "Maya Lin", "North America", 480000.0),
                ("CUST-102", "Meridian MedTech", "Strategic", "Arjun Mehta", "Europe", 620000.0),
                ("CUST-103", "Helios Energy Grid", "Enterprise", "Elena Rostova", "North America", 340000.0),
                ("CUST-104", "Veloce Logistics", "Growth", "Marcus Vance", "APAC", 145000.0),
                ("CUST-105", "Astra Semiconductor", "Strategic", "Kenji Sato", "APAC", 790000.0),
                ("CUST-106", "Nordik Freight", "Enterprise", "Freja Lindqvist", "Europe", 295000.0),
            ],
        )

        cur.executemany(
            "INSERT INTO inventory VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("SKU-401", "Solid-State LiDAR Array", "Sensors", "WH-SJC-01", 8, 30, 1240.0, "OptiCore Photonics", 6),
                ("SKU-402", "Industrial Edge Gateway", "Compute", "WH-FRA-02", 54, 25, 680.0, "SiliconBridge GmbH", 4),
                ("SKU-407", "Cryo-Valve Controller v3", "Actuators", "WH-SJC-01", 5, 20, 1890.0, "Nordic Fluidics AB", 9),
                ("SKU-410", "Thermal Telemetry Probe", "Sensors", "WH-SIN-01", 72, 30, 310.0, "OptiCore Photonics", 5),
                ("SKU-412", "High-Torque Servo Actuator", "Actuators", "WH-FRA-02", 11, 35, 950.0, "Kinetix Precision", 7),
                ("SKU-415", "Shielded EtherCAT Switch", "Networking", "WH-SJC-01", 43, 20, 420.0, "NetMatrix Corp", 3),
                ("SKU-419", "Cleanroom HEPA Filter Unit", "Facilities", "WH-SIN-01", 14, 15, 540.0, "PureAir Systems", 5),
                ("SKU-422", "Redundant PSU 2400W", "Power", "WH-FRA-02", 61, 20, 290.0, "VoltEdge Industrial", 3),
            ],
        )

        cur.executemany(
            "INSERT INTO shipments VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("SHP-9042", "Maersk Air Cargo", "Shenzhen, CN", "San Jose, US", "DELAYED_CUSTOMS", "Harmonized tariff inspection hold at SFO", 4, "2026-11-26T09:15:00Z"),
                ("SHP-9055", "DHL Global Freight", "Munich, DE", "Zurich, CH", "DELAYED_WEATHER", "Alpine rail corridor weather disruption", 2, "2026-11-26T10:30:00Z"),
                ("SHP-9061", "FedEx Priority", "Singapore, SG", "Tokyo, JP", "IN_TRANSIT", None, 0, "2026-11-26T11:00:00Z"),
                ("SHP-9070", "Kuehne+Nagel", "Rotterdam, NL", "Gothenburg, SE", "DELAYED_CARRIER", "Port berth congestion & vessel rotation", 3, "2026-11-26T08:45:00Z"),
                ("SHP-9088", "UPS Supply Chain", "Austin, US", "Chicago, US", "DELIVERED", None, 0, "2026-11-25T18:20:00Z"),
            ],
        )

        cur.executemany(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("ORD-7001", "CUST-101", "SKU-401", 18, 22320.0, "SHP-9042", "DELAYED", "2026-11-20T14:00:00Z"),
                ("ORD-7002", "CUST-105", "SKU-407", 12, 22680.0, "SHP-9042", "DELAYED", "2026-11-21T09:30:00Z"),
                ("ORD-7003", "CUST-102", "SKU-412", 24, 22800.0, "SHP-9055", "DELAYED", "2026-11-22T11:15:00Z"),
                ("ORD-7004", "CUST-106", "SKU-402", 15, 10200.0, "SHP-9070", "DELAYED", "2026-11-22T16:40:00Z"),
                ("ORD-7005", "CUST-103", "SKU-415", 20, 8400.0, "SHP-9088", "FULFILLED", "2026-11-18T08:00:00Z"),
                ("ORD-7006", "CUST-104", "SKU-410", 30, 9300.0, "SHP-9061", "SHIPPED", "2026-11-24T13:10:00Z"),
                ("ORD-7007", "CUST-101", "SKU-412", 10, 9500.0, "SHP-9055", "DELAYED", "2026-11-23T10:05:00Z"),
                ("ORD-7008", "CUST-102", "SKU-422", 16, 4640.0, "SHP-9088", "FULFILLED", "2026-11-19T17:50:00Z"),
            ],
        )

    conn.commit()
    conn.close()
