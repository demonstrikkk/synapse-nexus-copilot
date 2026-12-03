# Legacy vendor integration (archived)

These files belong to the previous vendor estate — **ERPNext** (ERP) and
**Zammad** (issue desk) — which was replaced by **Dolibarr** and **Gitea**.

They are kept for history only. They are **not** imported by the application,
are **not** part of any runtime path, and will not run: they reference
configuration classes that no longer exist. The live integration lives in:

- `agent_orchestrator/integrations/dolibarr_client.py`
- `agent_orchestrator/integrations/gitea_client.py`
- `integrations/dolibarr/main.py`
- `integrations/gitea/main.py`

Why they were replaced: ERPNext and Zammad together need roughly 8 GB of RAM.
The demo machine has 7.7 GB total with about 1.6 GB free, so neither stack could
run. Dolibarr (PHP + MariaDB) and Gitea (single Go binary) fit comfortably and
are independently developed applications with documented REST APIs.
