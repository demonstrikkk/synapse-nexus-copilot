 This is a much stronger foundation than the earlier version of Synapse Nexus. The change from synthetic ERP/support services to **live Dolibarr + Gitea integrations**, together with the reported 67 passing tests and live end-to-end runs, gives you something real to build on.

But I would not stop at making the current application more polished. I would change the way you think about the product.

**Do not build another chatbot that happens to have two MCP servers. Build an operational intelligence layer that can understand how a business problem travels across systems, prove what it knows, show the impact of a decision, and safely carry that decision through to completion.**

That is a much stronger product, a better hackathon story, and a more defensible set of differentiators.

One important qualification: I am treating the commit, test results and architecture you pasted as your reported state. I have not independently inspected private commit `06dd138` or rerun those tests. The GitHub connection suggestion has been surfaced; once you connect it, I can review the actual source rather than relying on the architecture description.

# **1. The product I would build**

# **Synapse Nexus**

## The cross-system operational intelligence and action layer

From fragmented records to explainable decisions and verified action.

**Business operations**

Dolibarr: customers, orders, products, stock, invoices and fulfilment.

**Engineering operations**

Gitea: issues, pull requests, commits, releases and repository activity.

**Synapse Nexus intelligence layer**

Discover capabilities · investigate across systems · connect evidence · calculate impact · recommend action · request approval · execute · verify

The interesting opportunity is the relationship between Dolibarr and Gitea.

Dolibarr knows what the business has committed to customers. Gitea knows what the engineering team is building, changing, fixing or delaying. Neither system independently gives a complete picture of the operational consequences of a software or engineering problem.

Nexus should connect those two perspectives.

For example:

> A product has an unresolved defect. Which open customer orders contain that product? Which deliveries are at risk? Which customers are most exposed? Is there a fix in progress? What would happen if we changed the release date? What actions should be taken first?

The answer should not be a paragraph generated from loosely related records. It should be a traceable investigation, with source records, relationship evidence, calculations and an action plan.

That is the central idea I would build around.

# **2. First, resolve the most important architectural issue**

Your new system-context diagram shows both:

- `direct_adapter`
- `synapse_hosted_mcp`

Those two paths need careful treatment.

If the investigation engine sometimes invokes an adapter directly and sometimes invokes its Synapse-generated MCP server, you risk having a system that appears to use Synapse but does not actually depend on Synapse for its main work.

That would weaken the project against the Track 3 judging criteria.

My recommendation is to make the core investigation path unambiguously MCP-first.

## **Recommended runtime architecture**

**React operations console**

Investigations · evidence · impact · approvals

**FastAPI control plane**

Auth · investigation orchestration · SSE · policy · persistence

**Investigation engine + capability registry**

Plans the investigation and chooses approved discovered tools

**Synapse-generated MCP servers**

**Dolibarr MCP**

Synapse Auto

**Gitea MCP**

Synapse Auto

**Dolibarr adapter**

Python / FastAPI

**Gitea adapter**

Python / FastAPI

**Dolibarr**

Real ERP / CRM data

**Gitea**

Real engineering data

**Governed execution boundary**

Approval · scoped credentials · idempotency · execution · postcondition verification

The important distinction is:

- The adapters communicate with real Dolibarr and Gitea installations.
- Synapse generates the MCP interfaces from the two adapter codebases.
- The investigation engine discovers and invokes those generated tools.
- Nexus owns the business-level investigation, evidence, permissions and action governance.
- No ordinary investigation silently falls back to an independent direct API path.

Direct adapter calls can still exist for infrastructure health checks, diagnostics or a clearly labelled degraded mode. But they should not count as Synapse-powered investigation executions.

Also, be precise in your presentation: Synapse is scanning your two separate Python adapter codebases, not scanning the entire Dolibarr and Gitea vendor products. Those adapters expose the vendor applications' real capabilities. That is a credible architecture; don't claim a capability Synapse did not actually perform.

# **3. Make Synapse a first-class part of the product**

This is one of the most important areas to get right.

The current Synapse CLI documentation identifies version `0.1.9`. It supports Auto route discovery in Python, TypeScript, Java, C#, Go and Rust. Custom composition is currently Python-only. Plain JavaScript and JSX are not scanned by the documented CLI. Hosted Auto creates a hosted MCP configuration; local Auto generates a Python MCP server for Python projects.&#x20;

[image](https://www.google.com/s2/favicons?domain=https://2ndbrainlabs.ai\&sz=32)

2ndbrainlabs.ai+2



That has direct implications for your design.

## **A. Use Auto as the foundation**

For each adapter:

1. Keep the Dolibarr adapter as its own independent Python project.
2. Keep the Gitea adapter as its own independent Python project.
3. Give both a properly documented API surface.
4. Run the actual Synapse CLI in each project.
5. Select only endpoints that have a real, tested business purpose.
6. Save the generated configuration and actual server identity.
7. Start or update the generated MCP servers through Nexus.
8. Fetch their actual MCP tool inventories and register those capabilities.

Do not recreate Synapse's output manually. Do not build a replacement MCP server and label it generated.

Your capability registry should know the difference between:

- A tool discovered by Synapse.
- A generated tool that was approved for use.
- A tool that has been disabled.
- A tool that has disappeared following discovery.
- A tool whose schema changed.
- A tool whose underlying endpoint is unavailable.

## **B. Use Custom mode selectively**

Custom mode is an opportunity to demonstrate something more sophisticated than simply exposing every REST endpoint.

For example, you could create one genuinely useful composite business operation from multiple functions inside a Python adapter.

However, do not use Custom to conceal the underlying operations or hardcode a workflow that the agent could not explain.

My recommendation:

- Auto: primary, comprehensive source-system access.
- Custom: one or two genuinely valuable composite tools.
- Nexus investigation engine: cross-system orchestration, evidence correlation and decision-making.

This gives each layer a distinct responsibility.

## **C. Make&#x20;**`--discover`**&#x20;a real capability lifecycle**

This is especially important because the hackathon explicitly judges the live update.

A genuine discovery demonstration should look like this:

1. **Start with the original tools**

   Nexus displays the actual generated Dolibarr and Gitea MCP tool inventories, with their build versions and server IDs.

2. **Change a real adapter capability**

   Add a new, useful, read-only route to one adapter. For example, one that provides engineering issue context suitable for operational impact analysis.

3. **Run Synapse discovery**

   Execute `synapse build --auto --discover` with the approved endpoint selection. The CLI's documented `--discover` behavior rescans changed source files. Hosted Auto rebuilds update the existing server rather than requiring a new server each time.&#x20;

   [image](https://www.google.com/s2/favicons?domain=https://2ndbrainlabs.ai\&sz=32)

   2ndbrainlabs.ai+1

4. **Reconcile the real tool inventory**

   Nexus must re-query the MCP server's tools, compare its previous and new schemas, identify new or changed capabilities and update the registry.

5. **Run a contract and policy check**

   New tools are not automatically trusted. Validate their name, schema, HTTP method, endpoint, permission classification and execution policy.

6. **Actually invoke the new capability**

   Ask a question that requires the new tool. Show the tool call, returned live record and its contribution to the investigation.

This is the difference between a script that prints that a new tool exists and a working system that adopts a new capability.

A key nuance: `--discover` refreshes Synapse's discovered surface. It does not, by itself, prove that Nexus has restarted or refreshed its MCP session, adopted the new tool schema, or successfully invoked the new capability. Those are Nexus responsibilities.

## **D. Hosted versus local mode**

I would retain support for both modes.

| Mode                | Use it for                                                   | Important consideration                                                                   |
| ------------------- | ------------------------------------------------------------ | ----------------------------------------------------------------------------------------- |
| Synapse Hosted Auto | Fast, visible hosted MCP deployment and live server updates  | Endpoint configuration and selected metadata are handled through Synapse's hosted service |
| Synapse Local Auto  | Python adapter projects, local execution and tighter control | Generated Python MCP server must be launched and refreshed by Nexus                       |
| Custom              | Purposeful composite capability generation                   | Python-only in the current documented CLI                                                 |

The CLI documentation explains what information is sent during hosted and local builds, including selected endpoint metadata, descriptions and, in some modes, source excerpts. Local mode avoids sending code to Synapse, but anonymous telemetry remains enabled unless you opt out with `SYNAPSE_TELEMETRY=0`.&#x20;

[image](https://www.google.com/s2/favicons?domain=https://2ndbrainlabs.ai\&sz=32)

2ndbrainlabs.ai+1



For your application, I would make that a visible configuration choice in the Integrations page rather than hiding it in environment variables.

# **4. The biggest opportunity: create a business-to-engineering impact graph**

This is where I would invest heavily.

The core problem is not that the AI cannot search two databases. It is that the business records in one system and the engineering records in another system have relationships that are not explicitly represented.

Nexus should build a small, deterministic **Operational Relationship Graph**.

For example:

## **Illustrative impact chain**

**Gitea issue #184**

Unresolved defect · inventory reservation failure

Explicit product/component mapping

**Product SKU: INV-42**

The affected product or component

Dolibarr order-line relationship

**Customer orders**

Orders containing the affected SKU

Delivery dates and order status

**Operational exposure**

# **3**

At-risk orders

# **2**

Customers

# **1**

Open blocker

Illustrative numbers, not live project data.

Every relationship needs a basis.

For example:

- Exact product SKU match.
- Explicit external record ID.
- A verified mapping maintained by an operator.
- A Gitea issue reference to an agreed product or component identifier.

Do not silently equate two records because their names look similar.

### **The relationship model**

Add a control-plane entity mapping layer containing fields such as:

| Field               | Purpose                                             |
| ------------------- | --------------------------------------------------- |
| Source system       | Dolibarr or Gitea                                   |
| Source object type  | Product, order, issue, pull request, release        |
| Source record ID    | Original record identifier                          |
| Target system       | The linked application                              |
| Target object ID    | Linked record identifier                            |
| Relationship type   | Affects, blocks, fixes, depends on, relates to      |
| Match method        | Exact ID, SKU, approved mapping, inferred candidate |
| Verification status | Verified, pending, rejected                         |
| Last verified       | Freshness of the relationship                       |

You do not need Neo4j for this. A relational graph implemented with SQLite tables and indexed foreign/reference keys is enough for this phase.

The important capability is not which graph database you choose. It is whether your relationships are explicit, inspectable and defensible.

# **5. Multiple USPs that can genuinely distinguish Nexus**

I would build around six differentiators, but implement them in order rather than attempting all of them simultaneously.

## **USP 1 — Proof-carrying answers**

Highest priority

Every important statement produced by Nexus should be backed by evidence from an actual system record.

For example:

**Claim:** Order `ORD-204` is at risk.

Supporting evidence could show:

- Dolibarr order `ORD-204`.
- Its product line contains SKU `INV-42`.
- Gitea issue `#184` affects SKU `INV-42`.
- The issue is still open.
- The order has a promised delivery date in the relevant period.

The user should be able to open every piece of evidence.

The investigation response should distinguish:

- Observed facts.
- Deterministic calculations.
- Relationship matches.
- AI interpretations.
- Hypotheses.
- Recommendations.
- Approved actions.
- Verified outcomes.

That separation is essential. An LLM's hypothesis must never become a database fact simply because it appeared in an answer.

## **USP 2 — Cross-system blast-radius analysis**

Signature feature

Most copilots explain what happened.

Nexus should explain **what else is affected because it happened**.

Examples:

> What is the business impact of issue #184?

> Which customer orders will be affected if release 3.7 slips by five days?

> Which open issues create the greatest exposure across current customer orders?

Build the impact calculator deterministically.

For example, order exposure can be based on real order values, affected products, current status, promised dates and issue severity. The application must show its formula and source records rather than presenting an arbitrary AI-generated risk score.

A risk score can still be useful, but show the individual factors contributing to it.

## **USP 3 — Safe action previews and reversibility**

Signature feature

Do not immediately execute whatever an agent suggests.

Create an action preview that shows:

- What record will change.
- What its current values are.
- What the proposed values will be.
- Why the change is recommended.
- Which policy permits it.
- Whether it is reversible.
- What verification will be performed afterward.

For example:

> Proposed: Change the priority of Gitea issue #184 and notify the responsible team.

The user sees the exact changes, approves them, and Nexus executes them.

For reversible changes, provide a rollback plan where the application can reliably restore the previous state. Do not call an action reversible if its effects include irreversible emails, notifications or external consequences.

## **USP 4 — Capability drift detection**

This could be one of your strongest Synapse-specific differentiators.

When a source application changes, Nexus should detect:

- A newly available endpoint.
- A removed endpoint.
- A changed argument schema.
- A changed response shape.
- A newly discovered mutation capability.
- An endpoint that has become unavailable.

It should then classify the change and determine which existing workflows depend on it.

A new read capability can be tested and reviewed. A new write capability must remain disabled until its policy and approval boundary are explicitly accepted.

The value is much greater than showing a new tool appearing in a list. You're showing that Nexus can keep its operating knowledge of connected systems synchronized as those systems evolve.

## **USP 5 — Temporal operational intelligence**

Make Nexus understand change over time.

Instead of only answering:

> What is the current order status?

Let it answer:

> What changed since yesterday, and does that change affect any existing investigations?

Track:

- Order status changes.
- Delivery date changes.
- Issue state changes.
- Pull request merges.
- Release publications.
- Newly affected customer orders.

Gitea provides webhook events for issue, pull request, push and release activity, with delivery IDs and HMAC signatures that should be verified before processing.&#x20;

[image](https://www.google.com/s2/favicons?domain=https://docs.gitea.com\&sz=32)

Gitea Documentation



For Dolibarr, use its REST API and supported event mechanisms where available; use incremental polling where appropriate. Dolibarr provides a REST interface and an API explorer, and API access is tied to a user-specific key.&#x20;

[image](https://www.google.com/s2/favicons?domain=https://github.com\&sz=32)

GitHub+1



## **USP 6 — An explicit uncertainty system**

This may sound less exciting, but it will make the product feel substantially more trustworthy.

Nexus should be able to say:

> I found three orders containing this product. I found two related Gitea issues. I could not establish whether the third issue affects this SKU because no verified relationship exists.

That is much more useful than confidently inventing a relationship.

Build explicit states:

`CONFIRMED`, `LIKELY`, `AMBIGUOUS`, `CONFLICTING`, `STALE`, `UNAVAILABLE`, `NOT_FOUND`.

An answer that accurately identifies missing information is a successful investigation, not an AI failure.

# **6. The workflows I would make first-class**

Do not make every workflow a hardcoded intent that routes to a fixed paragraph.

Create a general investigation engine, then give it reusable investigation patterns.

| Workflow                      | Systems          | What it answers                                                             |
| ----------------------------- | ---------------- | --------------------------------------------------------------------------- |
| Order-to-engineering impact   | Dolibarr + Gitea | Which orders and customers are affected by unresolved engineering issues?   |
| Customer operational 360      | Dolibarr + Gitea | What business commitments and engineering blockers relate to this customer? |
| Release impact analysis       | Dolibarr + Gitea | Which active orders could be affected by a release or deployment delay?     |
| Engineering priority analysis | Dolibarr + Gitea | Which engineering issues have the greatest business exposure?               |
| Operational change watch      | Dolibarr + Gitea | What new changes have altered the risk profile of existing orders?          |
| Action preparation            | Dolibarr + Gitea | What changes should be made, and what approvals are required?               |

The first three should be implemented deeply. The others can reuse the same evidence and relationship infrastructure.

### **Important: do not misrepresent Gitea as a customer support desk**

Gitea is an engineering collaboration platform with issues, pull requests, releases and repositories. It is perfectly suitable for the business-to-engineering connection.

It is not inherently a dedicated customer-support ticketing system.

That matters because the example Track 3 question mentions support tickets:

> Which customers are affected by this delayed shipment, and have they raised a support ticket?

You cannot truthfully answer the support-ticket part using Gitea unless your organization genuinely uses Gitea issues for that purpose.

There are two sensible paths:

**Path A — Keep the current two-system architecture.** Change the principal questions to business-to-engineering impact. This is the least disruptive and builds directly on the live Dolibarr + Gitea work you have already done.

**Path B — Add Zammad as a third system.** This gives you a genuine helpdesk and allows the original customer-support question to be answered properly.

My recommendation is Path A first, Path B after the two-system experience is excellent.

# **7. Additional third-party integrations worth considering**

I would not integrate ten applications just to make the architecture diagram look impressive. I would select additions that provide a new kind of operational evidence.

[Advanced Customization Settings — Zammad System Documentation  documentation](https://images.openai.com/static-rsc-4/C9FsV0MPUs5ufyQAr8TtiBhjHZHXwTu4AM0gPRHva3bqu1fT3vlNb8xwf2o-2fnMFb1ki55qel-kEVVw5aas7H9mjBnE4iPMI4E2AlMKAMqQGGYypF9jQvAXEwX4xqVjC0AYhMXFT9xgZxwc47yhnXfwYtgK1WdyrLgcr2ZAF0Y?purpose=inline)

**Zammad — Customer support**

Best next system

Adds real customer tickets, organizations, ticket history and customer-impact evidence. Its API supports ticket searches and record retrieval, subject to the API user's permissions.&#x20;

[image](https://www.google.com/s2/favicons?domain=https://docs.zammad.org\&sz=32)

Zammad System Documentation documentation+1



[API documentation](https://docs.zammad.org/en/latest/api/?utm_source=chatgpt.com)

[Issues](https://images.openai.com/static-rsc-4/2ru9RYMa1w9AlbS8c7OEI4oTnq4mlGqZtT-N5txNV7rGvLU9TD_Svjxe6XJtJ0rhA8Fgj5tjFF9wPLGOxnjE0fvVJMdK4Fb1Hr6u9x53S9HBX4p7gk-B-uJRjhJxjPSMfyZSsfWjwyOP4fW96JVRLk0BmYSmk7kRhKiQXYtnvYo?purpose=inline)

**Sentry — Technical incidents**

Gives Nexus real runtime errors, affected releases, stack traces and error frequency. Useful for connecting a business impact to the actual application failure.

[API documentation](https://docs.sentry.io/api/?utm_source=chatgpt.com)

[OpenTelemetry-native APM for Telemtra workspaces](https://images.openai.com/static-rsc-4/hwgaZJqGGMOQfAdbyePr-BZ9yNrkpBIvB-6qD4w4_KDwwON8r3yQi94ITc7Hiqmryfkt5nKVLpDOE34UfHdCBJPjnh-ejToBVEXC6EF6_ZQ1h6aMOrv4d0TSt4jg3V2oJ2J-HOeJpFuw8O9XYBSh-xh4CXjKqanLH1tQC1DZJQY?purpose=inline)

**OpenTelemetry — Execution observability**

Standardizes traces, spans and metrics across Nexus, adapters and model calls. It helps you demonstrate where an investigation spent its time and what it actually invoked.

[Documentation](https://opentelemetry.io/docs/?utm_source=chatgpt.com)

[Example - Tracing and Evaluation for the OpenAI-Agents SDK - Langfuse](https://images.openai.com/static-rsc-4/5cG2wZ8I0hc4UgMkqF3Bmo-o-3K0ioVWGfX06KrGIV54_cwil-x_NnhgdjjGdQbKq3Yl90QjiG-Su5XOVGJkRDHDpJosJ-rn2gbRFnXwBwfOElacOY8-SIIX2lXA_mmosVjuglefddXRjPkvTDRYxWDkJWaf3eFTDmTMAGTx9JE?purpose=inline)

**Langfuse — AI evaluation**

Tracks prompts, model calls, token usage, latency and structured evaluations. Useful for measuring whether the investigation model is actually improving results.

[Documentation](https://langfuse.com/docs?utm_source=chatgpt.com)

[Exemplo de recurso do Slack: conexões melhores para todo tipo de trabalho | Slack](https://images.openai.com/static-rsc-4/48sjxY6EOb1AFzfyNQsmYk_nkVCMWONsbxBtRLEQUDkR7aNhQNmPl-zuFpkUAhvYnpPRAH4Cr9hlxNtnSKbqukwgkLND7kPwlzx4_Jvn1deyZw9rFBqr5chfrsSj7oH-RSzgMdscJIQUGy-d0JsSelwr-iM6-VtO5YsYNSrhiv0?purpose=inline)

**Slack or Matrix — Notifications**

Sends approved operational summaries, escalation notifications and investigation links. Keep notifications downstream of the evidence and approval process.

### **My integration priority**

1. Dolibarr + Gitea: complete the existing core.
2. Zammad: add genuine support context if the original support-ticket question matters.
3. OpenTelemetry: make the entire execution path observable.
4. Langfuse: evaluate model quality and token efficiency.
5. Sentry and Slack/Matrix: add when they support a concrete workflow.

I would not introduce Temporal, Redis, Kafka, a vector database and a separate workflow platform right now. Your SQLite control plane is a sensible choice for this stage. Durable execution, an outbox, leases, retries and idempotency can be implemented without multiplying infrastructure.

# **8. The AI design: less agent theatre, more actual intelligence**

Your architecture already has a council pipeline. I would keep it, but not make it the default path.

Your own reported comparison is revealing:

|             | Baseline | Council |
| ----------- | -------- | ------- |
| Model calls | 1        | 13      |
| Tokens      | 488      | 18,000  |
| Duration    | 24 s     | 39 s    |
| Verdict     | CAUTION  | CAUTION |

The council used considerably more resources without improving that outcome.

That is not a reason to delete it. It is a reason to use it selectively.

### **Recommended AI responsibility split**

| Layer                 | Responsibility                                             |
| --------------------- | ---------------------------------------------------------- |
| Intent understanding  | Understand what the user is asking                         |
| Entity extraction     | Identify customers, orders, products, issues and releases  |
| Ambiguity detection   | Find missing or conflicting identifiers                    |
| Investigation planner | Build a bounded plan for the required system queries       |
| Source investigators  | Retrieve records from each system in parallel              |
| Evidence resolver     | Establish exact links and identify conflicts               |
| Impact calculator     | Deterministic calculations, not free-form model arithmetic |
| Answer synthesizer    | Explain the evidence and its limitations                   |
| Governance engine     | Decide whether an action is authorized                     |
| Execution verifier    | Re-fetch records and verify postconditions                 |

The LLM should not be the authority for permissions, numerical calculations, entity identity, approval validity or whether a mutation succeeded.

### **When to use the council**

Use it for cases such as:

- Conflicting information between systems.
- High-value or high-risk operational exposure.
- Several competing causal explanations.
- A complex decision with material uncertainty.

For ordinary questions, use a bounded investigation and a single synthesis step.

I would also introduce a model budget per investigation:

- Cheap model for intent classification.
- Stronger model for complex planning when necessary.
- Deterministic code for joins, validation and calculations.
- One synthesis call for the normal response.
- Council calls only when the expected decision value justifies them.

You already have Groq, a DeepSeek fallback and local inference capabilities in the described architecture. Make the provider strategy explicit and measurable. Do not let three model providers become three uncoordinated ways of generating answers.

# **9. Governance and execution must be exceptionally strong**

This is the part that can separate a convincing hackathon prototype from a credible enterprise product.

The system should never let an agent directly perform an unrestricted mutation simply because it found a write-capable tool.

I would design the approval and execution record around:

```
approval_id
investigation_id
action_type
source_system
target_record_id
proposed_changes
before_state_hash
proposed_state_hash
policy_version
requested_by
approved_by
expires_at
execution_nonce
idempotency_key
execution_status
verification_status
```

The sequence should be:

1. Agent recommends an action.
2. Deterministic policy validates it.
3. Nexus reads the current target state.
4. Nexus presents an exact before-and-after preview.
5. Authorized user approves that exact change.
6. Nexus validates the approval, expiry and target state again.
7. Executor performs the action with a scoped credential.
8. Nexus re-fetches the record.
9. Postconditions are checked.
10. Evidence and audit records are persisted.

There should be a hard distinction between read credentials and write credentials.

The generated Synapse tool inventory should classify every tool as read, write or administrative. New tools discovered by Synapse should not become available for mutation simply because they appeared after a rebuild.

I would also test direct access to the generated MCP mutation tools without a valid approval. It must fail at the execution boundary, not merely because the LLM usually chooses not to call it.

# **10. The frontend should feel like an operational product, not a chatbot dashboard**

Your biggest UI opportunity is to make the investigation itself the central experience.

Do not put the chat box in a large empty dashboard and surround it with decorative metrics.

I would design the application around five principal surfaces.

[BPMS.Ai — Governed Intelligent Operations Platform](https://images.openai.com/static-rsc-4/Y4aciWCSa4ZJvx25ewXK62hBcTceqBnHv8uzjtZwW8efgcTFfQs6OPQl2Xxf5nHOY9Hj61bzFOviMbUz13MjnSlQhOygCfrkaQnms9EQ_GL73idCI3emqEVYmZe2aCVuAI41gozBcPCK_ryW_NYIYPPx4N3gcV0eOI-2xmhiM2w?purpose=inline)

**01 — Operations Pulse**

Real current risks, active investigations, unresolved blockers, source health and recently verified actions. Every metric must be linked to real records.

[Building an AI Investigation Tool on Contradictions | TinyFish Blog](https://images.openai.com/static-rsc-4/5bKLRWaTQ0uggz-KQQnbKMQNjcQN-Th565ASySxb-kJM2HuTp8PFoFy34D8B5790VwkYy7frQduUtuWSp__jSfhApPFMdrM13c8h4fH1IfrCUSslMQVwiigDiDQbHMqgAbE5p0UG4WXireIpQD3okRtf9Qm4hfsQ2rzj4Aqwll8?purpose=inline)

**02 — Investigation Workbench**

Three areas: question and plan; evidence and relationship graph; answer and recommended decisions. Show source queries and tool execution as the investigation progresses.

[Kubernetes Incident Response: How to Find Blast Radius Before MTTR Spirals](https://images.openai.com/static-rsc-4/mNOkY2eJH6UXEoo0mWMCpzG-Jdgq6GVKvZMfZ14m9u0TzdNTO0ryGwD51c3x0SS60-0PUrDWYqykfGuHlEMXzPB76gQxF9WBNbQVWa59jDrOCus1y8kkDdOj95dgKb5NrysE9XOXjJcTZypHQfMTi8DyGx_PttUvLIt7Qrw9d98?purpose=inline)

**03 — Impact Explorer**

A navigable map of customer, order, product, engineering issue, PR and release relationships. Users should be able to move from a business impact to its original source records.

[Deployment Template | Devtron Docs](https://images.openai.com/static-rsc-4/boO1sCXphTBPrcEh_TpGJ4-94cd8c4EvYgL2BNz1cv1VFJNyUrxr1NpJZsSjlfE3wzMWAeBuUSlEW4AHyO73d8j28oshWgaYByTYHSYNTXBVc0Bbyiqf5zcnyono4GNJX_4RzNMlSLR5JwZsR83ZRXbFcz9Ys91FTcjB05N0zgA?purpose=inline)

**04 — Action Center**

Proposed changes, risk classification, before-and-after diffs, approval state, execution and verification. Make it obvious what has and has not happened.

[MCP Server Registry | Discover & Govern AI Agent Tools  | Kong Inc.](https://images.openai.com/static-rsc-4/5ri495gXV_iwQC5MroZoDdTRW9M6v9_WBbDZnYCe8B4TokhhlhcwL5unkq5U1uHGlA8G4LGVgTG5RFAQh57Y21gY_YhILZu77Tbh8tv2RcjFBbgKU0vZZfX8jzx0MUCM4Kyz0KC5gtcM_p-IAiu4Hlcx8WojygGWt2XSGy0yPqQ?purpose=inline)

**05 — Capability Studio**

Show the two Synapse projects, latest build, discovered endpoints, generated MCP tools, schema changes, policy status and live connectivity.

### **Visual direction**

I would use a restrained, editorial enterprise aesthetic:

- Strong typography and precise spacing.
- Dense but readable data tables.
- Minimal color, reserved for meaningful risk and status.
- Fast transitions rather than constant movement.
- A sophisticated relationship graph, but never one that obscures the underlying records.
- Clearly differentiated source systems.
- A consistent evidence panel.
- Real-time progress that is based on persisted events.

Animations should explain changes: a newly discovered capability, a relationship being confirmed, an approval being granted or an action being verified.

The UI should communicate that Nexus is observing and coordinating real systems, not merely generating text.

# **11. Make the entire system event-aware**

A great cross-system investigation should not need to start from scratch every time.

For example, a Gitea issue changes from `open` to `closed`. Nexus should receive the event, record it, identify related existing investigations and determine whether the operational risk has changed.

Gitea supports event webhooks for issue and pull request changes, releases and pushes. Its delivery IDs and HMAC signatures give you a foundation for secure, idempotent event ingestion.&#x20;

[image](https://www.google.com/s2/favicons?domain=https://docs.gitea.com\&sz=32)

Gitea Documentation



I would build:

- Webhook ingestion.
- Signature verification.
- Delivery deduplication.
- Persisted event log.
- Change detection.
- Targeted re-investigation.
- SSE notification to the console.
- Evidence freshness updates.

For systems without reliable push events, use incremental polling with cursors and explicit freshness metadata.

**Do not treat a successful HTTP request as proof that the data is fresh.**

Your existing `CURRENT`, `STALE`, `UNAVAILABLE`, `UNKNOWN` and `INVALID` statuses are a good starting point. Extend them across the actual investigation evidence, not only the connection-status panel.

# **12. Testing: prove the system, not just its individual functions**

The reported `67 passed`, `46/46` end-to-end and `26/26` council checks are encouraging. They are not, by themselves, enough to establish that the complete user-facing investigation always traverses the generated Synapse tools.

I would create a dedicated test matrix.

| Test category           | What must be proven                                                  |
| ----------------------- | -------------------------------------------------------------------- |
| Synapse generation      | Both actual adapter projects generate MCP servers using the real CLI |
| MCP invocation          | Nexus calls the generated servers and receives real results          |
| Live source integration | Results originate from Dolibarr and Gitea, not static fixtures       |
| Cross-system joins      | Relationships are correct and traceable                              |
| Dynamic discovery       | Newly discovered tool becomes usable after server/registry refresh   |
| Schema drift            | Changed tool contracts are detected and tested                       |
| Tool permissions        | Unauthorized and unapproved mutations are denied                     |
| Action verification     | The system re-fetches and verifies actual postconditions             |
| Idempotency             | Retrying an action cannot accidentally repeat it                     |
| Failure recovery        | Source outages, process restarts and lost responses are handled      |
| Freshness               | Stale and unavailable evidence cannot be presented as current        |
| UI integration          | All visible statuses and events come from actual backend state       |

I would add a benchmark with at least ten cross-system questions and known expected answers.

Each test should contain:

- The question.
- The expected records from each system.
- The expected relationships.
- The facts that must be included.
- The facts that must not be invented.
- Whether a clarification is required.
- Expected final answer characteristics.

Measure accuracy, evidence coverage, latency, cost and action safety separately.

Also compare your single-agent and council approaches on the same questions. A council should earn its extra cost through measurable improvement.

# **13. Specific technology decisions**

I would keep the current architecture relatively lean.

| Area                 | Recommendation                                            | Why                                                       |
| -------------------- | --------------------------------------------------------- | --------------------------------------------------------- |
| Frontend             | React + TypeScript + Vite                                 | Retain existing investment; improve the actual experience |
| API                  | FastAPI                                                   | Fits the current control plane and Python integrations    |
| Control plane DB     | SQLite WAL                                                | Low operational overhead, suitable for current scope      |
| Source applications  | Their own supported databases                             | Nexus must not replace or migrate vendor data             |
| MCP generation       | Official Synapse CLI                                      | Central to the Track 3 proof                              |
| MCP runtime          | Persistent managed sessions                               | Avoid repeatedly spawning servers                         |
| AI                   | Groq + local/provider fallback                            | Controlled model cost and flexibility                     |
| Model tracing        | Langfuse                                                  | Compare prompts, cost and outcomes                        |
| Technical tracing    | OpenTelemetry                                             | Understand the full execution chain                       |
| Event delivery       | Gitea webhooks + incremental source sync                  | Event-driven rather than constant full scans              |
| Background execution | Existing worker and SQLite leases/outbox                  | Avoid premature infrastructure complexity                 |
| Testing              | Pytest + live integration suites + frontend browser tests | Prove the complete product                                |

I would not introduce a vector database just because this is an AI project. Your principal data is structured and transactional. Use exact API queries and deterministic relationships first. Introduce semantic retrieval later for documents, free-text issue descriptions and knowledge-base material where it actually improves retrieval.

## **Version note**

Your diagram reports Dolibarr `24.0.3`. Dolibarr `24.0.4` was published on November 25, 2026, so that is now a newer patch release. Gitea `28.4.0` was published on November 15, 2026. The Synapse CLI documentation currently identifies `0.1.9`.&#x20;

[image](https://www.google.com/s2/favicons?domain=https://github.com\&sz=32)

GitHub+2



I would not silently upgrade either application during the current feature work. Pin the versions, run your entire live integration suite against the upgrade, then deliberately update the architecture and test report.

# **14. The implementation roadmap I would actually follow**

The order matters. Do not start with the UI animations, another model, or a fourth integration.

## **Phase 0 — Establish the real baseline**

Do this first

Audit commit `06dd138`, verify the actual runtime path, identify every direct adapter invocation, inspect Synapse build artifacts and confirm the exact test commands.

**Exit condition:** you can prove which generated MCP server each workflow uses and where every returned record originated.

## **Phase 1 — Make Synapse indispensable**

Fix the capability registry, MCP lifecycle, source attribution, schema reconciliation, persistent sessions and `--discover` update workflow.

**Exit condition:** both systems can be independently discovered, invoked, updated and verified through their generated MCP servers.

## **Phase 2 — Build the operational relationship layer**

Implement explicit Dolibarr/Gitea record mapping, evidence storage, relationship confidence and deterministic impact calculations.

**Exit condition:** Nexus can explain exactly why a Gitea issue affects a specific Dolibarr order.

## **Phase 3 — Generalize the investigation engine**

Implement bounded plans, parallel source investigations, clarification, evidence reconciliation, uncertainty and source-aware synthesis.

**Exit condition:** at least three different cross-system questions work without separate hardcoded answer flows.

## **Phase 4 — Make execution trustworthy**

Enforce least privilege, approval tokens, before-and-after previews, idempotency, durable execution records and postcondition verification.

**Exit condition:** an approved change succeeds, an unapproved change is denied, and the result can be verified from the source application.

## **Phase 5 — Event-driven operational intelligence**

Add webhooks, event deduplication, change detection, targeted re-investigations and real-time UI updates.

**Exit condition:** a meaningful change in Gitea updates the relevant operational impact view.

## **Phase 6 — Distinctive product experience**

Build the Investigation Workbench, Impact Explorer, Action Center and Capability Studio. Remove decorative demo data and wire every visible status to persisted backend state.

**Exit condition:** a new user can understand an investigation and act on it without understanding MCP, adapters or model orchestration.

## **Phase 7 — Optional third system and advanced intelligence**

Add Zammad for actual support tickets, then introduce advanced temporal monitoring, Sentry context and selective council investigations.

**Exit condition:** the third system contributes useful evidence without destabilizing the two-system core.

# **15. The demonstration I would prepare for the judges**

You need to demonstrate three things clearly: the real integration, intelligent cross-system reasoning and live capability evolution.

I would prepare a controlled but realistic dataset in the two real applications.

**Scenario: an engineering issue is putting customer orders at risk.**

Dolibarr contains real customer, product, order and delivery records. Gitea contains actual issues, pull requests, commits and release information. The relationship between product SKUs and engineering components is explicit.

Then run the following.

1. **Question 1 — Business-to-engineering impact**

   "Which open customer orders are affected by unresolved engineering issues? Rank them by delivery exposure and show me the evidence."

   Demonstrate both Synapse servers being invoked, explicit record matching and impact calculations.
2. **Question 2 — Change impact**

   "What would happen to these customer orders if the affected fix misses its planned release?"

   Show the relationship graph, release/issue evidence, deterministic calculations and uncertainty.
3. **Question 3 — Safe action**

   "Prepare the operational actions we should take, but don't execute anything yet."

   Show proposed changes, affected records, approval requirements and before-and-after previews.
4. **Live Synapse discovery**

   Add a useful read-only route to one adapter, run `synapse build --auto --discover`, refresh the generated server's tool inventory, show the new tool in Capability Studio, and ask a question that actually requires it.

This last step is extremely important. The user-facing application must successfully use the new tool. A terminal showing a successful Synapse build is not enough.

# **16. The definition of done**

I would not call the project complete until all of these are true.

- Two independent live business applications are connected.
- Two separate adapter codebases are genuinely processed by the Synapse CLI.
- Two generated MCP servers are used in the actual Nexus investigation path.
- Their actual tool schemas are discovered and tracked.
- `synapse build --discover` produces a real capability change.
- Nexus refreshes the relevant MCP session and capability registry.
- The newly discovered capability is actually invoked.
- Three cross-system investigations work with real records.
- Entity matching and calculations are explainable.
- Unsupported relationships are not fabricated.
- Evidence includes record IDs, timestamps and provenance.
- Mutation requires a valid, unexpired approval.
- Direct MCP mutation without approval is denied.
- Successful actions are re-fetched and verified.
- SSE events reflect persisted execution and investigation events.
- The UI is connected to real backend data and has no fake operational metrics.
- A reproducible setup and demo can be run by someone other than the developer.

# **17. What I would do immediately with your current commit**

There is one thing I would *not* do: give a coding agent the instruction to rebuild everything or "make it premium".

The current architecture already has substantial work in it. The correct next task is a strict implementation audit followed by targeted changes.

I would ask the coding agent to produce these artifacts before changing the code:

| Artifact             | What it should reveal                                                    |
| -------------------- | ------------------------------------------------------------------------ |
| Runtime call graph   | Every route from user question to actual system API                      |
| Synapse proof report | CLI commands, versions, server IDs, generated tool inventories           |
| Capability inventory | Every MCP tool, schema, endpoint, source and permission                  |
| Path audit           | Every direct adapter call and whether it bypasses MCP                    |
| Evidence audit       | How each claim is linked to actual records                               |
| Governance audit     | Where approval is enforced and whether direct calls can bypass it        |
| End-to-end trace     | One complete real investigation with tool invocations and record IDs     |
| Test coverage map    | Which tests prove the real path, and which only test isolated components |

I would specifically investigate whether the live E2E verification scripts actually call the Synapse-generated MCP servers or whether they call the FastAPI adapters directly. That is an important distinction because the tests can pass while the central Track 3 requirement remains unproven.

Also verify that the version labels, tool counts, server IDs and build records in the diagrams are obtained from actual runtime state, not manually maintained documentation.

**For the source audit:** connect the private GitHub repository to ChatGPT, or upload a ZIP of the project. Do not include `.env`, tokens, database files containing sensitive records, or private signing keys. I can then inspect the actual code and tell you exactly which parts to preserve, refactor, remove or implement.

## **My final recommendation**

Your strongest positioning is not "an AI agent that can use Dolibarr and Gitea."

It is:

**Synapse Nexus — an operational intelligence layer that connects business commitments to engineering reality, proves the impact of changes, and safely coordinates action across existing systems.**

The most memorable combination is:

1. **Proof-carrying investigation:** every meaningful answer has evidence.
2. **Business impact graph:** engineering changes are translated into actual customer and order impact.
3. **Capability evolution:** Synapse discovers changed system capabilities, and Nexus safely adopts them.
4. **Verified execution:** actions are previewed, approved, executed and checked against the real source systems.
5. **Temporal intelligence:** Nexus notices when the underlying situation changes and updates the impact.

Those five ideas work together. They are not five unrelated features.

The real wow factor is when a judge changes something in Gitea, watches Nexus discover and understand the change, sees which actual Dolibarr customer orders are now affected, asks a follow-up, approves a proposed action, and sees the source system confirm that the action happened.

That is the kind of demonstration that makes the architecture, product and user experience feel like one coherent invention. Repository access is confirmed. I inspected the private repository directly, including the current `master` branch, Synapse integration, runtime, investigation engine, approval/execution code, API routes, tests, frontend and architecture documentation.

**Repository audit**

Access confirmed

`demonstrikkk/synapse-nexus-copilot`

Current HEAD

06dd138

Default branch

**master**

Visibility

**Private**

Files in repository tree

**194**

Tests reported by project

**67 passed**

The test count comes from your project records. I performed a source inspection, not a local execution of the tests.

# **1. My overall verdict**

**You have made a substantial architectural improvement. This is now a genuine cross-system application, not simply the old synthetic demo with new branding. But the current implementation still has important correctness and governance defects.**

I would not rebuild it. I would preserve the majority of the architecture and make a focused set of changes.

Here is my assessment:

| Area                           | Assessment                                      |
| ------------------------------ | ----------------------------------------------- |
| Real vendor integration        | Strong foundation                               |
| Actual Synapse CLI integration | Implemented                                     |
| Hosted MCP runtime             | Implemented                                     |
| Cross-system investigation     | Working foundation, correctness issues          |
| Evidence and provenance        | Good primitives, incomplete coverage            |
| Approval architecture          | Good foundation, critical gaps                  |
| Execution verification         | Implemented, incomplete postconditions          |
| Live capability discovery      | Build exists; adoption into agent is incomplete |
| AI investigation               | Fixed workflow engine, not yet general-purpose  |
| Product design                 | Strong design direction                         |
| Temporal intelligence          | Not implemented                                 |
| Production security            | Not ready                                       |
| Hackathon differentiation      | Significant potential                           |

The biggest opportunity is not to add more AI agents.

It is to make the application **demonstrably trustworthy when it connects two independent systems and takes an action that has real consequences**.

# **2. What is already good — preserve this work**

There are several decisions I would actively protect during further development.

### **A. Your vendor architecture is now credible**

You have:

- Dolibarr as a separate ERP/CRM system.
- Gitea as a separate engineering and issue-tracking system.
- Independent read-only FastAPI adapters.
- Separate write credentials.
- A SQLite control plane for Nexus.
- An actual Synapse CLI integration.
- An MCP client that supports hosted and local transports.

This is a reasonable way to meet the Track 3 requirement without migrating either vendor application's data.

The adapters are Python projects exposing typed API surfaces; those are what Synapse scans. You are not directly scanning the entire Dolibarr PHP or Gitea Go codebases. That is perfectly defensible, but describe it accurately in your submission.

### **B. The Synapse integration is real**

I found actual CLI execution in:

[`agent_orchestrator/integrations/synapse_cli.py`](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/integrations/synapse_cli.py?utm_source=chatgpt.com)

The implementation:

- Invokes the actual `synapse build` command.
- Supports Auto and Custom modes.
- Supports local and hosted builds.
- Records build metadata.
- Extracts hosted server IDs.
- Connects through the official `@2ndbrainlabs-ai/synapse-mcp` bridge.
- Retrieves MCP tool inventories.
- Supports actual MCP tool calls.

The project documentation also records two hosted server IDs and their generated tool counts.

This is a significant improvement over a hand-written MCP server pretending to be generated by Synapse.

### **C. The persistent MCP hub is a good engineering decision**

[`mcp_hub.py`](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/integrations/mcp_hub.py?utm_source=chatgpt.com)

The dedicated event-loop thread and persistent session management address a real class of MCP/AnyIO lifecycle issues.

Keep this architecture. Improve its restart, refresh and failure semantics rather than replacing it.

### **D. The evidence system is worth preserving**

[`evidence/model.py`](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/evidence/model.py?utm_source=chatgpt.com)

I like that records have:

- A source system.
- A source record ID.
- A tool and provenance.
- A retrieval timestamp.
- A source update timestamp.
- A content hash.
- A freshness classification.
- A fact classification.

The distinction between `SOURCE_FACT`, `DERIVED`, `HYPOTHESIS`, `RECOMMENDATION` and `VERIFIED_OUTCOME` is exactly the kind of discipline this product needs.

### **E. The visual design has a coherent identity**

Your [`DESIGN.md`](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/DESIGN.md?utm_source=chatgpt.com) is much more considered than a generic dark dashboard.

The Night-Shift Dispatch Docket is a real design direction:

- Dark green-black surfaces.
- Warm bone text.
- Brass for interaction.
- Verdigris for verified outcomes.
- Oxblood for failures.
- Archivo and JetBrains Mono.
- Restrained movement and meaningful status indicators.

I would preserve this. The answer is not to replace it with another dashboard full of gradients and rounded cards.

The missing piece is a more powerful operational workspace, not a new visual identity.

# **3. Critical defects to fix before adding features**

These are the findings I would put at the top of the backlog.

## **P0 — Investigation data is accessible without authentication**

Critical

Your frontend stores an operator token and sends it with normal requests. That does not mean the backend enforces authentication on every protected resource.

In [`nexus_routes.py`](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/api/nexus_routes.py?utm_source=chatgpt.com), I found multiple routes that do not declare `require_authenticated_user`.

Examples include:

- `GET /api/nexus/investigations`
- `GET /api/nexus/investigations/{id}`
- `GET /api/nexus/investigations/{id}/events`
- `GET /api/nexus/approvals`
- `GET /api/nexus/executions`
- `GET /api/nexus/integrations`
- `GET /api/nexus/observability`
- `GET /api/nexus/exceptions`
- `GET /api/nexus/customers/search`

More importantly:

`GET /api/nexus/investigations/stream`

accepts an absent token and defaults to:

```
{"username": "guest-analyst", "role": "analyst"}
```

That means an unauthenticated caller can start an investigation through the streaming endpoint.

The older API routes in `main.py` also have unauthenticated query, stream and data-reading endpoints.

**Required fix:**

Every sensitive route must enforce backend authentication. Read-only does not mean publicly accessible.

Create an explicit public allowlist for truly public health information. Everything else must require authentication and the appropriate authorization.

For SSE, use an authenticated stream mechanism. Passing long-lived JWTs in query strings should also be avoided because URLs can end up in logs and other request metadata. A short-lived, single-use stream token or authenticated cookie-based design would be preferable.

References:

- [Nexus route definitions](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/api/nexus_routes.py?utm_source=chatgpt.com)
- [Legacy API routes](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/main.py?utm_source=chatgpt.com)
- [Frontend API authentication](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/frontend/src/api.ts?utm_source=chatgpt.com)

## **P0 — Default demo credentials are seeded unconditionally**

Critical

In `control_db.py`, an empty user table causes the application to create:

```
maya.lin / ops-manager-2026
arjun.mehta / finance-2026
junior.analyst / analyst-2026
```

This is useful for a controlled demonstration.

It is not acceptable as the default behaviour of a live enterprise application, particularly when `.env.example` specifies:

```
NEXUS_MODE=live
```

A fresh deployment should not silently create known privileged accounts.

**Required fix:**

Introduce:

```
NEXUS_DEMO_SEED=false
```

Demo users should only be created when explicitly enabled.

For a live deployment, require a one-time administrator bootstrap process, force the initial password to be changed and ensure demo credentials cannot remain active accidentally.

Also add a startup warning or hard failure if demo seeding is enabled in a non-development environment.

Reference: [control_db.py](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/control_db.py?utm_source=chatgpt.com)

## **P0 — JWT secret loading has an import-order problem**

This is a subtler issue.

`auth.py` captures the signing secret when the module is imported.

However:

1. `main.py` imports `.auth` before the Nexus routes.
2. The `.env.local` loading is implemented in `config.py`.
3. That configuration module is imported later.

Therefore, when the JWT signing secret exists only in `.env.local`, the authentication module may already have generated its temporary secret before the configuration loader reads the file.

The result is that JWT signing may use an ephemeral value even though a persistent value exists in the configuration file.

**Required fix:**

Load configuration before importing authentication components, or better, make JWT signing obtain its secret through a single centrally managed configuration mechanism.

In live mode, fail startup if the required persistent secrets are absent. Do not quietly generate a new signing secret for an enterprise deployment.

References:

- [auth.py](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/auth.py?utm_source=chatgpt.com)
- [config.py](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/config.py?utm_source=chatgpt.com)
- [main.py](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/main.py?utm_source=chatgpt.com)

## **P0 — Approval signatures do not prevent stale-state execution**

Critical

This is one of the most important defects.

Your approval mechanism correctly signs a canonical payload containing:

- The proposed action.
- The original pre-state.
- A hash of that state.
- The expected post-state.
- The investigation identifier.

That is good.

However, when an operator approves the action, `ApprovalService.decide()` verifies the signature and payload but does not compare the approved pre-state with the latest source-system state immediately before mutation.

Consider:

1. Nexus proposes a supplier order for 50 units.
2. The finance approver reviews the request.
3. Another operator changes the supplier or stock situation.
4. The finance approver approves the old proposal.
5. Nexus executes without rejecting the changed conditions.

The HMAC proves that the approval payload has not been modified. It does not prove that the external state is still appropriate for execution.

**Required fix:**

Immediately before any mutation:

- Re-fetch the target and related records.
- Recompute the required preconditions.
- Compare them with the signed pre-state.
- Reject or require a new approval when they materially differ.

I would add an explicit state:

`STALE_APPROVAL`

This should not be treated as an ordinary execution failure. It means the approved conditions are no longer valid.

Reference: [approval.py](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/governance/approval.py?utm_source=chatgpt.com)

## **P0 — Concurrent approvals can potentially execute twice**

Your `decide()` implementation reads an approval, checks its state, changes its status and then executes.

There is no atomic state transition that guarantees that only one concurrent request can claim a pending approval.

Two approval requests can both read `PENDING_APPROVAL` before either has transitioned the record.

There is another problem in `ExecutionEngine.execute()`:

```
if existing and existing["status"] in {"SUCCEEDED", "FAILED"}:    return existing
```

A pre-existing `RUNNING` execution is not treated as a reason to refuse a second execution.

That leaves a race where two requests could create two external comments or supplier orders.

**Required fix:**

Use an atomic claim operation:

```
PENDING_APPROVAL
      |
      | atomic compare-and-swap
      v
EXECUTION_CLAIMED
      |
      v
RUNNING
      |
      +----> SUCCEEDED
      |
      +----> FAILED
      |
      +----> OUTCOME_UNKNOWN
```

A second request must not be able to claim a record that has already been claimed.

Use SQLite transactions with appropriate locking and state checks, not just application-level checks.

Also add a concurrency test that submits two approvals simultaneously and proves that exactly one external mutation occurs.

## **P0 — Approval lacks a separation-of-duties check**

Your product documentation says the operator's proposal should require a separate approval boundary.

The implementation checks whether the approver's role belongs to the allowed roles for the action.

It does not check that:

```
actor != record["requested_by"]
```

This means an operations manager who creates a Gitea comment proposal can also approve it, because `operations_manager` is an allowed approver for that action.

For higher-risk operations, this is not sufficient separation of duties.

**Required fix:** Enforce a distinct approver for actions covered by the separation-of-duties policy. Make the policy configurable by action and risk level, and record both identities in the receipt.

# **4. Two investigation correctness bugs that could undermine your answers**

These are potentially more damaging to the product's credibility than a visual defect.

## **A. The supplier selection can be wrong**

Critical data correctness

In `investigation_engine.py`, the inventory workflow first tries to locate a product's actual supplier.

If that fails, it contains this fallback:

```
if supplier is None and suppliers:    supplier = {        "supplier_id": suppliers[0].get("id"),        "supplier_name": suppliers[0].get("name"),        "buy_price": _num(top.get("price")),    }
```

This means the first supplier in a general supplier listing can become the supplier for a product even when no verified product-to-supplier relationship exists.

That is not a defensible purchasing recommendation.

Imagine:

- Product A is manufactured by Supplier X.
- The supplier lookup fails.
- Supplier Y happens to be the first supplier returned by the API.
- Nexus proposes a purchase order for Supplier Y.

The user might then approve a real order based on a false relationship.

**Remove this fallback entirely.**

When no product-supplier relationship can be established, Nexus should say:

> Stock exposure is confirmed. A supplier order cannot be prepared because no verified supplier relationship was found.

That is the correct behaviour.

## **B. Your correlation can be marked verified for the wrong reason**

This is particularly important for cross-system accuracy.

In the fulfilment workflow, the code creates correlations for open Gitea issues and determines whether the relationship is verified using:

```
"verified": resolution.confidence >= 0.95
```

But `resolution.confidence` represents the confidence of the Dolibarr customer resolution, not the verification strength of that particular Gitea issue.

A customer can be correctly identified in Dolibarr while the issue relationship remains unverified.

The system can therefore mark an issue-to-customer correlation as verified because the customer itself was resolved confidently.

That is not valid evidence.

**Required fix:**

Each relationship must have its own verification evidence.

For example:

| Relationship evidence                   | Classification     |
| --------------------------------------- | ------------------ |
| Exact customer code in Gitea label      | Verified           |
| Exact Dolibarr order reference in issue | Verified reference |
| Customer name mentioned in issue text   | Candidate          |
| Similar product name                    | Candidate          |
| AI believes issue relates to customer   | Hypothesis         |

The confidence of the customer match must never be used as the verification confidence of an issue match.

Source: [investigation_engine.py](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/orchestration/investigation_engine.py?utm_source=chatgpt.com)

# **5. Your Track 3 live discovery experience is not complete yet**

Hackathon-critical

This is the single most important architectural issue for the competition.

You have real Synapse builds and MCP servers. You have a discovery endpoint. You have a frontend button that invokes discovery.

However, **a newly discovered MCP tool does not automatically become an operational capability of the investigation engine**.

Here is what happens in the current implementation.

### **Step 1 — Synapse build**

`POST /api/nexus/integrations/{integration_id}/discover` invokes the CLI.

The tool inventory is recorded.

That part exists.

### **Step 2 — MCP refresh**

The separate refresh route lists the MCP tools again.

However, it does not use the existing `MCPHub.restart()` method to invalidate the relevant persistent session.

### **Step 3 — Runtime capability registration**

Your `Runtime.registry()` method constructs a capability registry and caches it.

The registry begins with predefined capabilities such as:

```
dolibarr.list_customers
dolibarr.get_sales_order
dolibarr.list_products
gitea.list_issues
gitea.get_issue
```

`_overlay_mcp_capabilities()` replaces the corresponding capabilities when a generated tool has the same name.

But an entirely new tool discovered after a rebuild is not automatically registered as a new investigation capability.

The registry is also cached, so refreshing the tool list does not itself rebuild the investigation engine's view of the capabilities.

### **Why this matters**

Suppose you add:

```
@app.get("/carrier-performance")def carrier_performance():    ...
```

Synapse discovers it.

The new tool appears in the Integrations page.

But the investigation engine still has its old, static capability list.

The UI can expose a raw MCP call endpoint, but that is not the same thing as the agent understanding when and how to use the newly discovered capability.

### **What you need**

Build a proper **Capability Adoption Pipeline**:

**Synapse&#x20;**`--discover`

Actual source scan and build

**New MCP contract retrieved**

Actual tool name, description and JSON schema

**Capability policy validator**

Method, endpoint, schema, permissions and risk classification

**MCP session refresh + registry version**

New server contract becomes the active registry version

**Investigation engine can invoke it**

A real question requires the newly added capability

The pipeline should preserve versioned capability records. Existing investigations should continue referencing the capability version with which they started.

New capabilities must default to disabled until their schemas and permissions have been reviewed.

**This is the feature I would demonstrate to the judges.**

There should be no manual source-code editing of the agent's tool list after discovery.

Relevant files:

- [Runtime](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/runtime.py?utm_source=chatgpt.com)
- [MCP hub](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/integrations/mcp_hub.py?utm_source=chatgpt.com)
- [Capability registry](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/orchestration/capabilities.py?utm_source=chatgpt.com)
- [Synapse API routes](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/api/nexus_routes.py?utm_source=chatgpt.com)

# **6. The normal investigation path still bypasses Synapse**

This is another important discovery.

Your main investigation methods use `CapabilityRegistry`, which can invoke genuine Synapse-generated MCP tools.

But several supporting reads use the original vendor clients directly.

I found:

| Operation                              | Current path                                              |
| -------------------------------------- | --------------------------------------------------------- |
| Customer resolution                    | Direct Dolibarr and Gitea clients                         |
| Product-supplier lookup                | Direct Dolibarr client                                    |
| Some customer 360 operations           | Direct vendor clients                                     |
| Primary order/customer/issue retrieval | Capability registry, which may use MCP or direct fallback |

For example:

`entity_resolution.resolve_customer()` calls the vendor clients itself.

`_supplier_for_product()` calls:

```
self.dolibarr.product_suppliers(product_id)
```

That supplier lookup is not currently represented among the Synapse-generated Dolibarr tools.

The `customer_360` API route also directly uses the vendor clients.

This is not inherently wrong from a software-engineering perspective. A backend may have direct paths for diagnostics and controlled execution.

But it means you cannot claim that every operation or every fact in every investigation came through the generated MCP layer.

### **My recommended correction**

Introduce two explicit runtime modes:

| Mode                | Behaviour                                                                                               |
| ------------------- | ------------------------------------------------------------------------------------------------------- |
| `strict_synapse`    | Investigation reads must use approved Synapse-generated capabilities; missing tools block the operation |
| `diagnostic_direct` | Direct adapter calls may be used explicitly for debugging, with clearly labelled provenance             |

For your hackathon submission and demo, use `strict_synapse`.

Direct source calls remain appropriate for governed mutation execution, where you deliberately want a separate write credential and policy boundary.

Also, fix `_call()` failure evidence: it currently records `direct_adapter` provenance even when the failed operation was actually an MCP call. Failed evidence should retain the attempted transport and tool identity.

References:

- [Entity resolution](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/intelligence/entity_resolution.py?utm_source=chatgpt.com)
- [Investigation engine](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/orchestration/investigation_engine.py?utm_source=chatgpt.com)
- [Customer 360 API](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/api/nexus_routes.py?utm_source=chatgpt.com)

# **7. Governed execution needs stronger verification**

Your execution architecture is conceptually good. The checks need to become more rigorous.

## **A. Supplier-order verification is incomplete**

The current execution verifier checks:

- Whether the order exists.
- Whether the supplier matches.
- Whether line count matches.
- Whether quantities match.
- Whether the order remains a draft.

But it does not compare the actual product IDs and unit prices on the resulting supplier order to the approved request.

Two wrong product lines with matching quantities could pass those checks.

Your end-to-end verification script separately checks the created product line. That is good, but the production receipt itself must contain the complete postcondition verification.

The receipt must not claim `verified=true` without checking the product identity and the material commercial fields that were approved.

## **B. Execution needs an unknown-outcome state**

Suppose Dolibarr successfully creates a supplier order, but the network response is lost before Nexus receives it.

Nexus might record a failure even though the order exists.

For a real purchase operation, that is a dangerous state.

Introduce:

`OUTCOME_UNKNOWN`

Then add reconciliation:

1. Identify the intended operation using a unique operation marker or fingerprint.
2. Query the vendor system.
3. Check whether the mutation actually succeeded.
4. Recover the actual record ID if it did.
5. Retry only when it is established that no mutation occurred.

Do not automatically retry an operation whose external outcome is uncertain.

## **C. Gitea comments are not the same as escalation**

The `support_escalation` workflow recommends escalating an issue to a high-priority queue.

But the actual action is:

```
gitea.comment_issue
```

It posts a comment.

It does not change priority, labels, assignee or issue state.

Either implement an actual approved escalation action or call the recommendation what it really is:

> Add the investigation findings to the issue.

Also, when the user names a customer but provides no issue number or customer code, the current support-escalation path can select the highest-priority open issue without first filtering by the named customer. That must be corrected. An investigation must never attach information to an unrelated issue because it happens to rank first.

Reference: [investigation_engine.py](https://github.com/demonstrikkk/synapse-nexus-copilot/blob/master/agent_orchestrator/orchestration/investigation_engine.py?utm_source=chatgpt.com)

# **8. Your confidence and evidence system needs one improvement**

You have a transparent confidence formula:

```
0.35 baseline
+ 0.05 per current evidence record
+ 0.10 per verified correlation
capped at 0.95
```

I appreciate the fact that you have not simply asked an LLM to invent its confidence.

However, the implementation also includes evidence with `freshness=UNKNOWN` in the evidence count used for confidence.

That means data with no usable source update timestamp can contribute to a value presented as confidence in the investigation.

Also, a fixed evidence-count formula is not necessarily a calibrated measure of the probability that an answer is correct.

### **What I would change**

Separate three measures:

**Evidence coverage**

How much of the requested investigation was successfully retrieved?

**Relationship certainty**

How many important cross-system relationships were independently verified?

**Answer reliability**

How accurately has the overall approach performed on a known evaluation set?

You can retain a confidence value later, but it should be calibrated using benchmark results.

For now, I would prefer:

```
Evidence coverage: 82%
Verified relationships: 3 / 4
Freshness: 1 source UNKNOWN
Unresolved questions: 1
```

This provides more useful information to the operator than an unexplained confidence of 0.85.

# **9. Your AI architecture is not yet a general-purpose copilot**

There are four investigation workflows:

- `fulfilment_investigation`
- `inventory_procurement`
- `customer_360`
- `support_escalation`

The AI can help classify intent, clarify entities and synthesize answers.

But the main investigation engine still has fixed methods for each intent.

That is a workflow engine with AI assistance, not yet a general-purpose cross-system investigation planner.

That is not necessarily a weakness. A bounded workflow is often safer and cheaper.

I would extend it with a **bounded adaptive investigation planner**.

Example:

User:

> An engineering fix is delayed. Which customers will be affected, and what should operations know before the next delivery commitment?

The planner should:

1. Identify that the question spans engineering and ERP.
2. Resolve the relevant issue, product and orders.
3. Retrieve source records from both systems.
4. Check exact relationships.
5. Identify missing information.
6. Calculate deterministic business impact.
7. Select additional tools only when necessary.
8. Produce evidence-backed findings.
9. Recommend actions without executing them.

The planner may use new capabilities discovered by Synapse, but it must obey the same bounded tool-call limits and capability permissions.

Keep the council opt-in. Your project itself reports that the council used far more model calls and tokens without producing a better verdict in its comparison. Do not spend 13 model calls on questions that a straightforward investigation can answer with one synthesis call.

# **10. UI assessment: keep the design, upgrade the experience**

The current application already has:

- Investigate.
- Council.
- Exception queue.
- Approvals.
- Executions.
- Customer 360.
- Integrations.
- Observability.

The visual language is thoughtful. I would not replace it.

However, the next version needs a much more distinctive operational experience.

These are the additions I recommend:

[Cortex AgentiX — Build, Deploy and Govern the Agentic Workforce of the Future - Palo Alto Networks](https://images.openai.com/static-rsc-4/Y1F4f1JDcfhwx5rkmYddZGZ9jyjsnCvTu_uvOcHsmqr2SONuPxTwoDrqOia5NWB6KwSNdk6CXrNSKslrOdsQeFZRrrc_WqNLHeZQu94EbQAOSSCTQpykZkvyQUXM6fKH4Ihwhrob1n7mp96ShjryWcm50-dAOdgJY4xbzfgDc1M?purpose=inline)

**01. Investigation Workbench**

A structured workspace showing the question, investigation plan, tool calls, source records, findings, limitations and recommendations together.

[vFunction Expands AI-Driven Architectural Observability Platform to Solve for Technical Debt in Distributed Application Architectures](https://images.openai.com/static-rsc-4/dJbzV0QeSExytBwQnatDXb4_JvS8tLB7gWGKL0ytOzUNfYTLQelyHGA3VaBKENa6MgivbNmoKc2UalZ9alOfo6f29FbbZqvkd8Ig2_rEiJS5GW95OfxZq8REw1KhETqKMqjhTrFOCoB5R30aHmw-yWz_PVPXRUvoOMazysdyptQ?purpose=inline)

**02. Impact Explorer**

A navigable relationship view connecting customers, sales orders, products, Gitea issues, pull requests and releases. Every edge should show its verification method.

[JetBrains Air — Developer Tools — Visalytica](https://images.openai.com/static-rsc-4/hp-v4Wi_prWjyWwDI3MNpvgcEjdnVjIMubxP4Tner3xbbVG4q58T3HARipZ1k3n-oKvISb3T3-K2upXMz7-Wik1_0dcxNHvnb9j0ertoH5-dHapVYDoCjnIg8wU5dHmYlMNBE4DGkho_Gn6eNVhlMEOSNbWjZle6bCK55XgJYdA?purpose=inline)

**03. Action Docket**

Show the exact pre-state, proposed state, approval identity, expiry, execution history and verified result as one coherent record.

[MCP Server Registry | Discover & Govern AI Agent Tools  | Kong Inc.](https://images.openai.com/static-rsc-4/5ri495gXV_iwQC5MroZoDdTRW9M6v9_WBbDZnYCe8B4TokhhlhcwL5unkq5U1uHGlA8G4LGVgTG5RFAQh57Y21gY_YhILZu77Tbh8tv2RcjFBbgKU0vZZfX8jzx0MUCM4Kyz0KC5gtcM_p-IAiu4Hlcx8WojygGWt2XSGy0yPqQ?purpose=inline)

**04. Capability Studio**

The Synapse layer becomes inspectable: source project, latest build, discovered tools, schema differences, permissions, session state and adopted registry version.

[R-Vision SIEM - Функции, отзывы и цена](https://images.openai.com/static-rsc-4/U5vVvIS9M9z96RvAw_X4JD7kyxPzTfS0TcJXQfN7qBWU276lvvkJpNj0pM3tlNpozdluKqoK_nNjntfrkwCH-4uV-pCD5nry0a4BrZPp1NFqIShQYsYwxYGS3-lJ9hYHRRGOdNgb9WI_FbGQesj4R_e9yWZKN47a_vDih51AtV8?purpose=inline)

**05. Operational Timeline**

A time-ordered view of source-system changes, investigation refreshes, approvals and verified actions.

The Operational Timeline requires real vendor-event ingestion, not just replaying Nexus investigation events. That feature does not currently exist in the repository.

Likewise, the Impact Explorer should be driven by actual verified relationships rather than an AI-generated decorative graph.

# **11. Other things I found that should be cleaned up**

| Finding                                                                             | Recommended action                                                   |
| ----------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| Old `/api/integrations/discover` still uses the internal AST scanner                | Remove it from the live product or gate it as legacy                 |
| Old `/api/config/export` still exports retired sandbox MCP server configurations    | Remove from the live application                                     |
| Old sandbox services and archived ERPNext/Zammad material remain in the repository  | Keep the archive if needed, but isolate it clearly                   |
| `scripts/demo_discover.ps1` still demonstrates the old temporary Orders ERP example | Replace it with the current Dolibarr/Gitea live discovery experience |
| README/runtime references `docs/VENDOR_STACK.md`, but that document is missing      | Restore the document or fix the references                           |
| Migration history records versions 3 and 4 while comments describe later migrations | Implement explicit migration versioning                              |
| Local build tool-list errors can be converted into an empty tool list               | Preserve the actual error and mark the build unusable                |
| Build status can become `SUCCEEDED` before usable tools are confirmed               | Separate `BUILD_SUCCEEDED` from `MCP_READY`                          |
| No GitHub Actions workflows are present in the current tree                         | Add CI and required checks                                           |
| Browser verification is mostly a DOM/headless smoke test                            | Add real Playwright interaction tests                                |

A further point: `SYNAPSE_MCP_TRANSPORT=auto` and the default registry configuration permit a direct-adapter fallback when a usable MCP server is unavailable.

That is useful for developer diagnostics, but your submission demo should have a strict mode so it cannot quietly pass while Synapse is not in the actual investigation path.

# **12. The actual distinctive product I would develop from this repository**

After studying the implementation, I would refine the original product idea slightly.

I would position Synapse Nexus as:

# **Synapse Nexus**

## **The operational intelligence layer between business commitments and engineering reality.**

**It connects what an organization has promised to customers with what its engineering teams are actually delivering.**

# **01**

**Proof-carrying answers**

Every important claim has supporting records.

# **02**

**Blast-radius analysis**

Engineering problems become visible business exposure.

# **03**

**Capability evolution**

Synapse discovers changes; Nexus adopts them under policy.

# **04**

**Governed execution**

Approved changes are executed and independently verified.

**The distinguishing promise**

"Nexus does not merely tell you what happened. It shows you what is affected, how it knows, what should happen next, and whether the approved action actually succeeded."

## **The most valuable new feature: Operational Blast Radius**

This is what I would make the signature feature.

Imagine a Gitea issue changes.

Nexus identifies the affected component, establishes its relationship to a Dolibarr product, searches the real orders that contain that product, calculates affected business commitments and generates an evidence-backed impact report.

Not:

> There are several possibly affected customers.

But:

> Three active orders contain the affected SKU. Two have delivery commitments inside the risk period. One has an explicitly linked engineering issue. The remaining relationship is unverified because the issue does not identify the customer's order.

That sort of honesty is part of what makes the product impressive.

## **Third-party integrations**

I would not add a third system until the existing two are excellent.

After that:

| Integration     | Priority    | Why                                                                            |
| --------------- | ----------- | ------------------------------------------------------------------------------ |
| Zammad          | High, later | Real customer support tickets if you want the original support-ticket scenario |
| OpenTelemetry   | High, later | Trace the full investigation from Nexus through MCP and vendor APIs            |
| Langfuse        | Medium      | Compare model calls, tokens, latency and answer quality                        |
| Sentry          | Medium      | Connect application errors and releases to engineering/business impact         |
| Slack or Matrix | Medium      | Send approved notifications and investigation summaries                        |

One terminology point: Gitea is an issue tracker, not inherently a customer helpdesk. Keep the current business-to-engineering story honest. Add Zammad later if actual customer-service tickets become important.

# **13. The implementation plan I recommend for this exact repository**

I would turn this into a sequence of controlled engineering milestones.

**P0 — Correctness and security**

First

Authentication on every sensitive route; demo account isolation; JWT secret loading; atomic approval claims; separate approver enforcement; stale-state revalidation; supplier-selection correctness; correlation correctness; exact postcondition verification.

**Acceptance:** no unauthenticated access to business data, no self-approval where policy forbids it, no duplicate mutation under concurrent requests, and no false verified relationship.

**P1 — Synapse as the actual runtime**

Track 3 critical

Strict Synapse mode; accurate build readiness; MCP session restart; dynamic tool contract reconciliation; versioned capability registry; new tool adoption; evidence provenance for every supporting read.

**Acceptance:** a newly discovered tool becomes usable by a normal investigation without editing a hardcoded registry list.

**P2 — Investigation intelligence**

Product differentiation

Generalized bounded planning; explicit entity relationship records; issue-to-product/order mapping; relationship verification; deterministic blast-radius calculations; evidence coverage and uncertainty reporting.

**Acceptance:** three distinct cross-system questions work with evidence and relationship explanations.

**P3 — Enterprise operations**

Reliability

Unknown-outcome reconciliation; durable execution leases; vendor webhooks; change-triggered re-investigation; outbox; retry policies; rate limits; TLS and deployment configuration.

**Acceptance:** source changes and execution failures are handled without losing the audit trail or inventing success.

**P4 — Distinctive product experience**

Experience

Investigation Workbench; Impact Explorer; Action Docket; Capability Studio; Operational Timeline; keyboard accessibility; Playwright browser tests.

**Acceptance:** an operator can understand, investigate, approve and verify a real cross-system operation without needing to understand the internal architecture.

**P5 — Advanced integrations**

Expansion

Zammad, OpenTelemetry, Langfuse, Sentry and notifications, selected by actual workflow value.

**Acceptance:** each integration adds demonstrable evidence or an operational capability, not just another icon in the integrations page.

# **14. The hackathon demo I would prepare**

Your current live E2E script is a good foundation. It already checks real vendor connectivity, recorded Synapse builds, cross-system evidence, approval and mutations.

But it does not currently prove the complete live `--discover` adoption lifecycle.

I would redesign the demo around these four scenes:

**Scene 1 — Investigate**

> Which customer orders are exposed by unresolved engineering issues? Show me the actual source records and explain how the relationships were established.

Show both Synapse-generated MCP servers being invoked.

**Scene 2 — Calculate impact**

> Which affected orders have the greatest delivery exposure, and what remains uncertain?

Show order values, delivery commitments, issue states and explicit relationship confidence.

**Scene 3 — Prepare and execute**

> Prepare the necessary operational action, but do not execute it until I approve.

Show the signed pre-state, proposed change, approver role, expiry and verification conditions. Approve and then show the real vendor record being re-read.

**Scene 4 — Live capability evolution**

Add a new read-only API route to one adapter.

Run:

```
synapse build --auto --all-endpoints --discover
```

Then show:

1. The new tool in the generated MCP inventory.
2. The schema change in Capability Studio.
3. The MCP session being refreshed.
4. The capability becoming available to the investigation engine.
5. A new question that actually invokes the discovered tool.

That final scene is the most important Track 3 proof.

# **15. What I would measure before calling it exceptional**

I would create a dedicated benchmark dataset with at least 20 questions and expected results.

Measure:

| Metric                       | What it demonstrates                                      |
| ---------------------------- | --------------------------------------------------------- |
| Cross-system answer accuracy | Whether the answer is correct                             |
| Evidence coverage            | Whether key claims have source records                    |
| Relationship precision       | Whether linked records are genuinely related              |
| Uncertainty accuracy         | Whether ambiguous evidence is labelled correctly          |
| Synapse invocation rate      | Whether investigation reads truly use generated MCP tools |
| Discovery adoption time      | How quickly a new tool becomes usable                     |
| Mutation safety              | Whether prohibited actions are prevented                  |
| Postcondition accuracy       | Whether successful actions are truly verified             |
| Latency                      | How quickly the investigation runs                        |
| Model cost                   | Whether added intelligence is worth its expense           |

I would also add adversarial tests for the specific defects identified above:

- Same approval submitted concurrently.
- A supplier changes after approval is proposed.
- A Gitea issue with a similar customer name but wrong customer code.
- A supplier lookup that returns no product relationship.
- A newly discovered write tool.
- An MCP server that rebuilds but fails to start.
- A vendor mutation succeeds but its response is lost.
- An investigation where source update timestamps are missing.

Those tests will be much more valuable than adding another 50 superficial unit tests.

# **My final recommendation**

Your project has enough architecture now that I would **stop adding more subsystems temporarily**.

There are four things that need to become exceptional:

1. The system must never claim a relationship it cannot prove.
2. The actual Synapse-generated tools must be the investigation engine's real, refreshable capability surface.
3. No approved action may execute against stale state, execute twice or claim success without complete verification.
4. The operator must be able to see exactly how the system reached its conclusion.

Then build the Blast Radius feature and the Capability Studio around those foundations.

The current `DESIGN.md`, evidence records, MCP hub, control plane, approval mechanism and real vendor adapters give you a worthwhile foundation. Preserve them.

**The target should be a system where a judge can change a real record in Gitea, watch Synapse discover a new capability, ask Nexus a question it could not answer before, see the impact on actual Dolibarr orders, approve an action and inspect the verified receipt.**

That is a much stronger result than an ordinary two-system chatbot.

I have completed this as a static source audit of the current private repository. I have not modified the branch or independently run your local vendor environment. The highest-value next engineering task is to fix the P0 issues and implement the complete Synapse capability-adoption pipeline before expanding the product further. ,do the said  work,store these as refefencesfor yourself if you feel you arre hallunicating,reread  these  okay,make it work out  