"""Unit tests for the Dolibarr and Gitea clients.

Network access is replaced with ``httpx.MockTransport`` so the tests exercise
the real request construction, header handling, normalisation and error mapping
without touching a live vendor.
"""
import httpx
import pytest

from agent_orchestrator.config import DolibarrConfig, GiteaConfig
from agent_orchestrator.integrations.dolibarr_client import (
    DolibarrClient,
    DolibarrHTTPError,
    DolibarrNotFound,
    DolibarrWriteBlocked,
)
from agent_orchestrator.integrations.gitea_client import (
    GiteaClient,
    GiteaHTTPError,
    GiteaNotFound,
    GiteaWriteBlocked,
)


def _dol_config() -> DolibarrConfig:
    return DolibarrConfig(base_url="http://dolibarr.test", api_key="read-key", page_size=50)


def _gitea_config() -> GiteaConfig:
    return GiteaConfig(
        base_url="http://gitea.test",
        token="read-token",
        owner="nexus-admin",
        repo="support",
        page_size=50,
    )


def test_dolibarr_read_only_client_refuses_writes_before_network():
    client = DolibarrClient(_dol_config(), read_only=True)
    with pytest.raises(DolibarrWriteBlocked):
        client.create_supplier_order(4, [{"product_id": 1, "qty": 5, "unit_price": 118.0}])


def test_dolibarr_sends_api_key_and_normalises_thirdparty():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["api_key"] = request.headers.get("DOLAPIKEY")
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        return httpx.Response(
            200,
            json=[
                {
                    "id": "2",
                    "name": "Apex Components",
                    "code_client": "CU-APEX-001",
                    "client": "1",
                    "fournisseur": "0",
                    "date_modification": "1796346520",
                }
            ],
        )

    client = DolibarrClient(_dol_config(), transport=httpx.MockTransport(handler))
    rows = client.list_customers(search="Apex", limit=5)
    assert captured["api_key"] == "read-key"
    assert captured["path"].endswith("/thirdparties")
    assert rows[0]["id"] == 2
    assert rows[0]["code"] == "CU-APEX-001"
    assert rows[0]["is_customer"] is True
    assert rows[0]["updated_at"].endswith("Z")


def test_dolibarr_maps_404_and_500():
    def not_found(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "not found"})

    client = DolibarrClient(_dol_config(), transport=httpx.MockTransport(not_found))
    with pytest.raises(DolibarrNotFound):
        client.get_customer(404)

    def server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    client = DolibarrClient(_dol_config(), transport=httpx.MockTransport(server_error))
    with pytest.raises(DolibarrHTTPError) as excinfo:
        client.get_customer(500)
    assert excinfo.value.status_code == 500


def test_dolibarr_normalises_product_stock_and_purchase_prices():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/purchase_prices"):
            return httpx.Response(
                200,
                json=[{"fourn_id": "4", "fourn_name": "Meridian Supply", "fourn_price": "118.00000000", "fourn_qty": "1", "fourn_unitprice": "118.00000000"}],
            )
        return httpx.Response(
            200,
            json={
                "id": "1",
                "ref": "SKU-ROTOR-01",
                "label": "Rotor Assembly",
                "price": "184.00000000",
                "seuil_stock_alerte": "50",
                "stock_reel": "12",
                "status": "1",
            },
        )

    client = DolibarrClient(_dol_config(), transport=httpx.MockTransport(handler))
    product = client.get_product(1)
    assert product["stock"] == 12.0
    assert product["reorder_level"] == 50.0
    suppliers = client.product_suppliers(1)
    assert suppliers[0]["supplier_id"] == 4
    assert suppliers[0]["buy_price"] == 118.0


def test_gitea_read_only_client_refuses_writes():
    client = GiteaClient(_gitea_config(), read_only=True)
    with pytest.raises(GiteaWriteBlocked):
        client.create_comment(1, "should not happen")


def test_gitea_sends_token_and_normalises_issue_labels():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["authorization"] = request.headers.get("authorization")
        captured["path"] = request.url.path
        return httpx.Response(
            200,
            json=[
                {
                    "number": 1,
                    "title": "Apex Components - rotor order delayed",
                    "body": "",
                    "state": "open",
                    "labels": [{"name": "cust:CU-APEX-001"}, {"name": "priority/high"}],
                    "user": {"login": "nexus-admin"},
                    "comments": 0,
                    "created_at": "2026-12-04T00:42:34Z",
                    "updated_at": "2026-12-04T00:42:34Z",
                }
            ],
        )

    client = GiteaClient(_gitea_config(), transport=httpx.MockTransport(handler))
    issues = client.list_issues(state="open", limit=5)
    assert captured["authorization"] == "token read-token"
    assert captured["path"] == "/api/v1/repos/nexus-admin/support/issues"
    assert issues[0]["labels"] == ["cust:CU-APEX-001", "priority/high"]


def test_gitea_maps_404_and_500():
    def not_found(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "not found"})

    client = GiteaClient(_gitea_config(), transport=httpx.MockTransport(not_found))
    with pytest.raises(GiteaNotFound):
        client.get_issue(999)

    def server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "boom"})

    client = GiteaClient(_gitea_config(), transport=httpx.MockTransport(server_error))
    with pytest.raises(GiteaHTTPError) as excinfo:
        client.get_issue(500)
    assert excinfo.value.status_code == 500
