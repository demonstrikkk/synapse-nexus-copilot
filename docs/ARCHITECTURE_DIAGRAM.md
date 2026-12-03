# Architecture Diagrams

Mermaid source for the system as it is built today. Every node below maps to a
real module, route, table or process in this repository. Status labels follow
`docs/MIGRATION_LEDGER.md`: **verified** means it ran against the live stack,
**opt-in** means it exists but is off unless a flag enables it.

- [1. System context](#1-system-context)
- [2. Control-plane components](#2-control-plane-components)
- [3. Investigation flow](#3-investigation-flow)
- [4. Approval, mutation and verification](#4-approval-mutation-and-verification)
- [5. Council pipeline (opt-in)](#5-council-pipeline-opt-in)
- [6. Evidence and control data](#6-evidence-and-control-data)
- [7. Runtime and deployment](#7-runtime-and-deployment)

---

## 1. System context

Who talks to what. The operator never reaches a vendor directly, and the model
never holds a write credential.

```mermaid
flowchart LR
    operator(["Operator<br/>browser"])

    subgraph nexus["Synapse Nexus control plane · FastAPI :8000"]
        spa["React console + landing<br/>frontend/dist"]
        api["REST API + SSE<br/>api/nexus_routes.py"]
        engine["Investigation engine<br/>orchestration/"]
        council["Council pipeline<br/>council/ · opt-in"]
        gov["Governance + execution<br/>governance/approval.py"]
        reg["Capability registry<br/>orchestration/capabilities.py"]
        db[("SQLite control DB<br/>data/synapse_control.db")]
    end

    subgraph adapters["Integration adapters · FastAPI"]
        adap_erp["Dolibarr adapter :8121<br/>integrations/dolibarr/main.py"]
        adap_its["Gitea adapter :8122<br/>integrations/gitea/main.py"]
    end

    subgraph vendors["Independent vendor applications"]
        dolibarr["Dolibarr 24.0.3<br/>ERP / CRM · :8081"]
        mariadb[("MariaDB 11.4<br/>:3307")]
        gitea["Gitea 28.4.0<br/>issue desk · :3000"]
    end

    subgraph models["Model providers"]
        groq["Groq<br/>openai/gpt-oss-120b"]
        sie["Superlinked SIE<br/>DeepSeek fallback · bge-m3"]
    end

    synapse["Synapse CLI 0.1.9<br/>hosted MCP servers<br/>Dolibarr 9 tools · Gitea 5 tools"]

    operator --> spa
    spa --> api
    api --> engine
    api --> council
    api --> gov
    api --> db
    engine --> reg
    council --> reg
    engine --> db
    council --> db
    gov --> db

    reg -->|"direct_adapter"| adap_erp
    reg -->|"direct_adapter"| adap_its
    reg -->|"synapse_hosted_mcp"| synapse
    synapse -->|"MCP tools"| adap_erp
    synapse -->|"MCP tools"| adap_its

    adap_erp --> dolibarr
    dolibarr --> mariadb
    adap_its --> gitea

    gov -->|"write credentials"| adap_erp
    gov -->|"write credentials"| adap_its

    engine --> groq
    engine --> sie
    council --> groq
    council --> sie
```

Read and write credentials are separate. `nexus-reader` / `nexus-read` are the
only keys the registry can use; `nexus-writer` / `nexus-write` exist solely
inside the execution step and are rejected on read-only clients. The model is
never given either.

---

## 2. Control-plane components

The backend as a module map. Solid edges are imports/calls; dotted edges are
conditional activation at runtime.

```mermaid
flowchart TB
    subgraph entry["Entry points"]
        main["main.py<br/>app, auth, static, legacy routes"]
        nr["api/nexus_routes.py<br/>/api/nexus/*"]
        cr["api/council_routes.py<br/>/api/council/*"]
    end

    subgraph runtime["Runtime composition · runtime.py"]
        rt["Runtime<br/>lazy singletons"]
        settings["config.py<br/>Settings + env"]
        registry["CapabilityRegistry"]
    end

    subgraph intel["Intelligence"]
        intent["intelligence/intent.py<br/>deterministic classifier"]
        entity["intelligence/entity_resolution.py"]
        llm["intelligence/llm.py<br/>Groq + SIE fallback"]
        sem["intelligence/semantic.py<br/>bge-m3 intent assist"]
    end

    subgraph orch["Orchestration"]
        inv["orchestration/investigation_engine.py<br/>bounded adaptive loop"]
        caps["orchestration/capabilities.py<br/>typed tool contracts"]
    end

    subgraph councilpkg["Council · NEXUS_COUNCIL_ENABLED"]
        cgraph["graph.py<br/>LangGraph StateGraph"]
        specs["specialists.py<br/>4 mandates"]
        cons["consensus.py<br/>deterministic verdict"]
        mem["memory.py<br/>runs · memory · A2A"]
        rag["rag.py<br/>semantic recall"]
        forge["toolforge.py<br/>reviewed catalogue"]
    end

    subgraph govpkg["Governance"]
        appr["governance/approval.py<br/>HMAC · expiry · RBAC"]
        repo["persistence/repository.py"]
        evid["evidence/model.py<br/>freshness + fact class"]
    end

    subgraph clients["Vendor clients"]
        dcli["integrations/dolibarr_client.py"]
        gcli["integrations/gitea_client.py"]
        hub["integrations/mcp_hub.py"]
        syn["integrations/synapse_cli.py"]
    end

    main --> nr
    main --> cr
    nr --> rt
    cr --> rt
    rt --> settings
    rt --> registry
    rt --> inv
    rt --> llm
    rt --> sem
    rt -.->|"when enabled"| cgraph

    inv --> intent
    inv --> entity
    inv --> caps
    inv --> evid
    inv --> repo
    inv --> llm
    intent --> sem

    cgraph --> specs
    cgraph --> cons
    cgraph --> mem
    cgraph --> rag
    cgraph --> forge
    cgraph --> inv

    caps --> dcli
    caps --> gcli
    caps --> hub
    forge --> caps
    hub --> syn
    appr --> dcli
    appr --> gcli
    appr --> repo
```

---

## 3. Investigation flow

A question becomes evidence and findings. Nothing here mutates a vendor record.

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant A as FastAPI
    participant E as Investigation engine
    participant I as Intent + entity
    participant R as Capability registry
    participant X as Adapter / MCP
    participant V as Vendor
    participant L as LLM
    participant D as Control DB

    B->>A: POST /api/nexus/investigations
    A->>D: create investigation
    A->>E: run(query, actor)
    E->>I: classify intent
    I-->>E: intent + confidence (deterministic baseline)
    opt baseline inconclusive
        E->>I: semantic assist (bge-m3, label only)
    end
    E->>I: resolve entity by verified identifier
    alt ambiguous
        E-->>A: clarification required (no guessing)
    end
    E->>E: build bounded plan
    loop bounded tool calls
        E->>R: invoke(capability, args)
        R->>X: HTTP or MCP tool
        X->>V: real read
        V-->>X: record
        X-->>R: typed result + provenance
        R-->>E: data
        E->>D: evidence row (freshness, fact class)
        E-->>B: SSE event (monotonic sequence)
    end
    E->>L: interpret evidence (schema-validated)
    L-->>E: findings + narrative
    E->>D: findings, steps, proposed actions
    E-->>A: result
    A-->>B: investigation + evidence + proposals
```

Provenance is recorded per row: `direct_adapter`, `mcp_stdio_tool`,
`synapse_hosted_mcp` or `forged_tool`. Freshness is one of `CURRENT`, `STALE`,
`UNAVAILABLE`, `UNKNOWN`, `INVALID`.

---

## 4. Approval, mutation and verification

The only path that can change a vendor record. Every gate is enforced by the
backend, not by the model.

```mermaid
sequenceDiagram
    autonumber
    participant O as Operator
    participant A as FastAPI
    participant G as Governance
    participant D as Control DB
    participant X as Write adapter
    participant V as Vendor
    participant C as Read client

    O->>A: propose action
    A->>G: validate against action schema
    G->>C: fetch the current record
    C-->>G: current state
    G->>G: impact analysis / dry run
    G->>G: canonical serialization
    G->>G: HMAC sign + expiry
    G->>D: store proposal (PENDING)
    A-->>O: approval request + signature

    O->>A: POST /api/nexus/approvals/{id}/decide (approve)
    A->>A: authenticate approver
    A->>G: check RBAC for action + role
    G->>G: verify signature, expiry, payload hash
    G->>D: idempotency claim
    alt already executed
        G-->>A: existing receipt (no second write)
    end
    G->>X: execute with dedicated write credential
    X->>V: real mutation
    V-->>X: accepted
    X-->>G: response
    G->>C: re-fetch the record
    C-->>G: post-state
    G->>G: assert postconditions
    alt postconditions pass
        G->>D: receipt + VERIFIED_OUTCOME + audit
        G-->>A: execution SUCCEEDED
    else postconditions fail
        G->>D: failure + audit
        G-->>A: execution FAILED
    end
    A-->>O: verified result
```

---

## 5. Council pipeline (opt-in)

The same `StateGraph` runs all five variants; the variant only changes which
nodes are active and how many debate rounds execute.

```mermaid
flowchart TD
    start(["POST /api/council/runs"]) --> retrieve
    retrieve["retrieve<br/>episodic memory (v5)"] --> gather
    gather["gather<br/>reuse the investigation engine"] --> plan
    plan["plan<br/>evidence-bound brief"] --> deliberate
    deliberate["deliberate<br/>specialists produce opinions"] --> debate
    debate["debate<br/>cross-critique"] --> after_debate{"after_debate"}
    after_debate -->|"rounds remain"| revise
    after_debate -->|"no rounds"| consensus
    revise["revise<br/>revise opinions"] --> after_revise{"after_revise"}
    after_revise -->|"debate again"| debate
    after_revise -->|"done"| consensus
    consensus["consensus<br/>deterministic agreement + decision"] --> forge
    forge["forge<br/>wrap a missing read (v5)"] --> synthesize
    synthesize["synthesize<br/>judge narrative, schema-validated"] --> persist
    persist["persist<br/>run · opinions · A2A transcript"] --> done(["response"])

    subgraph variants["Variant activation"]
        v1["v1_direct<br/>single generalist · 1 call"]
        v2["v2_plan_execute<br/>planner + bounded loop"]
        v3["v3_supervisor<br/>route to 1–2 specialists"]
        v4["v4_reflexion<br/>+ critic + 1 revision"]
        v5["v5_council<br/>4 specialists · 2 rounds · memory · RAG · forge"]
    end
```

Decision rules live in `council/consensus.py` and are computed, not asked of a
model: `PROCEED`, `CAUTION`, `BLOCK` or `INSUFFICIENT`, with an agreement score,
named conflicts and dissent. A single opinion has no quorum and can never read as
unanimous. A forged tool is `VALIDATED` only after a live call and `APPROVED`
only by `operations_manager` or `admin`.

---

## 6. Evidence and control data

SQLite holds Nexus's own state only. Vendor business records stay in Dolibarr and
Gitea; evidence rows are references plus the observed snapshot.

```mermaid
erDiagram
    users ||--o{ approvals : decides
    investigations ||--o{ investigation_steps : has
    investigations ||--o{ investigation_events : emits
    investigations ||--o{ evidence_records : cites
    investigations ||--o{ findings : produces
    investigations ||--o{ approvals : proposes
    approvals ||--o| workflow_executions : executes
    workflow_executions ||--o| action_receipts : proves
    integrations ||--o| integration_health : reports
    synapse_builds ||--o{ generated_tools : exposes
    integrations ||--o{ synapse_builds : builds
    entity_mappings }o--|| integrations : maps
    investigations ||--o{ model_invocations : records
    council_runs ||--o{ council_messages : transcript
    council_runs ||--o{ council_memory : remembers

    investigations {
        text investigation_id PK
        text query
        text intent
        text status
        real confidence
        text created_at
    }
    evidence_records {
        text evidence_id PK
        text investigation_id FK
        text source_system
        text provenance
        text retrieval_status
        text freshness
        text content_hash
        text observed_json
    }
    findings {
        text finding_id PK
        text investigation_id FK
        text finding_type
        text fact_category
        text severity
        real risk_score
    }
    approvals {
        text approval_id PK
        text investigation_id FK
        text execution_id
        text workflow_name
        text action_hash
        text approval_signature
        text idempotency_key
        text status
        text expires_at
        text approved_by
        text approver_role
    }
    workflow_executions {
        text execution_id PK
        text approval_id FK
        text status
        text verification_json
    }
    action_receipts {
        text receipt_id PK
        text execution_id FK
        text action_type
        text target_system
        text target_record
        integer verified
        text verification_json
    }
    council_runs {
        text run_id PK
        text variant
        text decision
        real agreement
        real confidence
        int total_tokens
        int elapsed_ms
    }
    forged_tools {
        text tool_id PK
        text name
        text system
        text status
        text spec_json
        text validation_json
    }
```

Full table list: `users`, `integrations`, `integration_configs`,
`integration_health`, `synapse_builds`, `generated_tools`, `candidate_routes`,
`investigations`, `investigation_steps`, `investigation_events`,
`evidence_records`, `findings`, `approvals`, `workflow_executions`,
`execution_events`, `action_receipts`, `entity_mappings`, `model_invocations`,
`audit_events`, `automation_state`, `schema_migrations`, plus the four council
tables.

---

## 7. Runtime and deployment

Local, single-host topology used for every verified run. Ports are the real ones
from this workspace.

```mermaid
flowchart LR
    subgraph host["Single Windows host"]
        subgraph web["Web tier"]
            uvicorn["uvicorn :8000<br/>FastAPI + static console"]
        end
        subgraph svc["Adapter tier"]
            a1["Dolibarr adapter :8121"]
            a2["Gitea adapter :8122"]
        end
        subgraph data["Vendor tier"]
            d["Dolibarr :8081"]
            m[("MariaDB :3307")]
            g["Gitea :3000"]
        end
        sqlite[("data/synapse_control.db")]
        cli["Synapse CLI 0.1.9<br/>hosted MCP servers"]
    end

    cloud_groq["Groq API"]
    cloud_sie["Superlinked SIE API"]

    uvicorn --> a1
    uvicorn --> a2
    uvicorn --> sqlite
    uvicorn --> cli
    cli --> a1
    cli --> a2
    a1 --> d
    d --> m
    a2 --> g
    uvicorn --> cloud_groq
    uvicorn --> cloud_sie
```

The adapters are the only components that hold vendor URLs and credentials.
`SYNAPSE_MCP_TRANSPORT=auto` prefers the hosted MCP servers and falls back to the
locally generated `synapse_auto_server.py` modules; both were exercised, and the
hosted path is the production default.

---

## What the diagrams deliberately omit

- The legacy sandbox (`services/orders_erp`, `services/support_desk`) and the
  retired ERPNext/Zammad adapters: present in the tree, off the product path.
- The rejected Synapse **custom-track** artefact: archived, not part of the
  runtime.
- Any flow where the model holds a credential, signs an approval, or writes a
  vendor record. Those flows do not exist.
