from __future__ import annotations

from agent_orchestrator.config import Settings
from agent_orchestrator.runtime import Runtime


def test_health_reports_model_roles_without_network(tmp_path, monkeypatch):
    """Regression: ``health()`` must call the llm factory, not the bound method."""
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    from agent_orchestrator.control_db import init_control_db

    init_control_db()

    health = Runtime(Settings()).health()

    assert health["llm"]["status"] in {"CONFIGURED", "NOT_CONFIGURED"}
    assert health["semantic"]["status"] in {"CONFIGURED", "NOT_CONFIGURED"}
    assert health["config"]["llm"]["fallback_provider"] is not None
