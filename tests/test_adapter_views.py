from integrations.dolibarr import main as dolibarr_adapter


class _FakeClient:
    def list_products(self, limit=50):
        return [
            {"id": 1, "ref": "SKU-ROTOR-01", "stock": 12, "reorder_level": 50},
            {"id": 2, "ref": "SKU-BEARING-02", "stock": 300, "reorder_level": 120},
            {"id": 3, "ref": "SKU-NO-REORDER", "stock": 0, "reorder_level": 0},
            {"id": 4, "ref": "SKU-AT-LIMIT", "stock": 10, "reorder_level": 10},
        ]


def test_stock_risk_returns_only_products_at_or_below_reorder(monkeypatch):
    monkeypatch.setattr(dolibarr_adapter, "_client", lambda: _FakeClient())

    payload = dolibarr_adapter.stock_risk(limit=200)

    assert payload["evaluated"] == 4
    assert payload["count"] == 2
    assert [row["ref"] for row in payload["products"]] == ["SKU-ROTOR-01", "SKU-AT-LIMIT"]
    assert payload["products"][0]["deficit"] == 38
    assert payload["products"][0]["severity"] == "CRITICAL"
    assert payload["products"][1]["severity"] == "LOW"
    assert "deficit = reorder_level - stock" in payload["formula"]
