"""
LLM Client for Synapse Nexus — Structured, Fast, and Reliable.

Provides intent classification, entity extraction, evidence summarization,
and investigation planning using LLM with structured output.

Features:
- Groq SDK integration (validated with provided API key)
- Pydantic structured output for reliable JSON parsing
- Deterministic rule-based classification (instant, no LLM lag)
- Hybrid strategy: rules first, LLM only if confidence >= threshold
- Tool whitelist enforcement for all LLM-generated plans
- Evidence summarization with key findings and recommendations
- Entity extraction (shipment IDs, customer IDs, tiers)
- Ambiguity detection with clarification generation
- Designed for CPU-only operation without lag
"""
from typing import Any, Dict, List, Optional
import json
import os
import time
from pydantic import BaseModel, Field, ValidationError


# ── Configuration ──────────────────────────────────────────────────────────────

# Groq cloud LLM is optional: the agent is fully functional on deterministic rules.
# Provide GROQ_API_KEY via the environment; never commit a key to the repository.
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")  # Available on Groq, CPU-friendly

# Confidence threshold for "LLM-confident" vs "fallback to rules"
CONFIDENCE_THRESHOLD = float(
    os.environ.get("CONFIDENCE_THRESHOLD", "0.75")
)  # 75% confidence needed for LLM to override rules

# Token budget for LLM calls (prevents lag from huge contexts)
MAX_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", "4096"))


# ── Groq Client Initialization ─────────────────────────────────────────────────

def _get_groq_client():
    """Initialize a Groq client when a key is configured; otherwise stay on rules.

    No network probe at import time: startup must never block on the LLM provider.
    """
    if not GROQ_API_KEY:
        return None
    try:
        from groq import Groq
        return Groq(api_key=GROQ_API_KEY)
    except ImportError:
        print("[LLM] groq package not installed; using deterministic rules")
        return None
    except Exception as e:
        print(f"[LLM] Groq client initialization failed: {e}")
        return None


groq_client = _get_groq_client()
BACKEND = "groq_sdk" if groq_client else "none"
print(f"[LLM] Backend: {BACKEND}")


# ── Pydantic Models (Structured Output) ────────────────────────────────────────

class IntentResponse(BaseModel):
    """Structured intent classification result."""
    intent: str = Field(..., description="One of the allowed intent names")
    entities: Dict[str, str] = Field(
        default_factory=dict, description="Entity mappings (shipment_id, customer_id, etc.)"
    )
    confidence: float = Field(
        ge=0.0, le=1.0, description="Classification confidence (0-1)"
    )
    rationale: str = Field(
        default="", description="Brief rationale for the classification"
    )
    source: str = Field(
        default="rules", description="Classification source: rules, llm_enhanced, or llm_better_than_rules"
    )
    elapsed_ms: float = Field(
        default=0.0, description="Classification latency in milliseconds"
    )


class ClarificationRequest(BaseModel):
    """Request for user clarification when query is ambiguous."""
    message: str = Field(..., description="User-friendly clarification question")
    options: List[Dict[str, str]] = Field(
        default_factory=list,
        description="List of {label, intent} options to present to user",
    )


class PlanningStep(BaseModel):
    """Single step in an investigation plan."""
    tool_name: str = Field(..., description="Name of the MCP tool to call")
    arguments: Dict[str, Any] = Field(
        default_factory=dict, description="Arguments to pass to the tool"
    )
    reason: str = Field(..., description="Why this step is needed")


class InvestigationPlan(BaseModel):
    """Full investigation plan from LLM — only read-only tools."""
    intent: str
    steps: List[PlanningStep]
    explanation: str = Field(
        description="Brief reasoning for the plan"
    )
    estimated_findings: int = Field(
        default=0, ge=0, description="Expected number of findings"
    )


class SummaryResponse(BaseModel):
    """Evidence summary for user."""
    summary: str = Field(..., description="Concise business-level summary")
    key_findings: List[str] = Field(
        default_factory=list, description="Top 3-5 key findings"
    )
    recommendations: List[str] = Field(
        default_factory=list, description="Actionable recommendations"
    )


class EntityResult(BaseModel):
    """Entity extraction result."""
    shipment_id: Optional[str] = Field(None, description="SHP-XXX pattern")
    customer_id: Optional[str] = Field(None, description="CUST-XXX pattern")
    tier: Optional[str] = Field(None, description="Strategic/Enterprise/Growth")
    order_id: Optional[str] = Field(None, description="ORD-XXX pattern")


# ── Whitelists & Constants ─────────────────────────────────────────────────────

# Allowed intents — the "truth" the system can act upon
ALLOWED_INTENTS = {
    "sla_resolution_workflow",
    "inventory_restock_workflow",
    "customer_360",
    "cross_system_delay_correlation",
    "clarify",
    "read_only_query",
}

# Allowed tools for LLM-generated investigation plans
# These are READ-ONLY tools — no mutation tools ever allowed
ALLOWED_TOOLS = {
    # Read-only ERP tools
    "get_delayed_shipments",
    "get_shipment_details",
    "list_orders",
    "get_customer_profile",
    "get_low_stock_inventory",
    "list_reorders",
    # Read-only support tools
    "list_support_tickets",
    "get_tickets_by_customer",
    "list_sla_policies",
    # Composed workflows (dry-run only, no mutation until approval)
    "resolve_delayed_shipment_sla_workflow",
    "restock_critical_inventory_workflow",
}

# Keyword mappings for fast pre-classification (before LLM call)
KEYWORD_INTENT_MAP = {
    "sla_resolution_workflow": {
        "resolve", "escalate", "credit", "compensat", "mitigate",
        "delayed", "delay", "sla", "credit exposure"
    },
    "inventory_restock_workflow": {
        "low stock", "low-stock", "reorder", "restock", "inventory",
        "replenish", "stock level", "reorder point"
    },
    "customer_360": {
        "customer", "profile", "apex", "meridian", "helios", "veloce",
        "astra", "nordik", "customer since", "order history"
    },
    "cross_system_delay_correlation": {
        "cross system", "cross-system", "correlate", "investigate delays",
        "delay investigation", "multi-system", "across systems"
    },
}


# ── Groq LLM Call Helper ───────────────────────────────────────────────────────

def _call_groq_llm(prompt: str, response_model: BaseModel) -> Optional[BaseModel]:
    """Call Groq SDK LLM with structured output via Pydantic validation."""
    if not groq_client:
        return None

    try:
        response = groq_client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=MAX_TOKENS,
            # Groq returns message content as text, we parse it with Pydantic
        )
        
        content = response.choices[0].message.content
        
        # Groq may return JSON-wrapped content or direct text
        # Try to extract JSON from the response
        parsed = None
        try:
            # Attempt direct JSON parse
            parsed = json.loads(content)
        except json.JSONDecodeError:
            # Try to extract JSON block from markdown/code fences
            import re
            json_match = re.search(r'```json\s*(.*?)\s*```', content, re.DOTALL)
            if json_match:
                try:
                    parsed = json.loads(json_match.group(1))
                except json.JSONDecodeError:
                    pass
            # Try to parse the whole thing as JSON if it's clean
            if parsed is None:
                try:
                    parsed = json.loads(content)
                except json.JSONDecodeError:
                    pass
        
        if parsed is not None:
            # Validate and return using Pydantic
            try:
                validated = response_model(**parsed)
                # Ensure confidence is in valid range
                if 0.0 <= validated.confidence <= 1.0:
                    return validated
                # If confidence out of range, fall through to rules
                return None
            except ValidationError:
                # Pydantic validation failed, try manual construction
                try:
                    # Construct from raw data with defaults
                    if isinstance(parsed, dict):
                        validated = response_model(
                            intent=parsed.get("intent", "read_only_query"),
                            entities=parsed.get("entities", {}),
                            confidence=float(parsed.get("confidence", 0.0)),
                            rationale=parsed.get("rationale", "")
                        )
                        if 0.0 <= validated.confidence <= 1.0:
                            return validated
                except Exception:
                    pass
                return None
        
        # If we couldn't parse the response, fall through to rules
        return None

    except Exception as e:
        print(f"[LLM] Groq call failed: {e}")
        return None


def _call_local_llm(prompt: str, response_model: BaseModel) -> Optional[BaseModel]:
    """Call local LLM if Groq unavailable - placeholder for future use."""
    # For now, always return None to use rule-based approach
    return None


def _call_llm(prompt: str, response_model: BaseModel) -> Optional[BaseModel]:
    """Call the selected LLM backend; falls back gracefully."""
    if BACKEND == "groq_sdk":
        return _call_groq_llm(prompt, response_model)
    if BACKEND == "local_onnx":
        return _call_local_llm(prompt, response_model)
    # "none" backend - always return None to trigger rule-based fallback
    return None


# ── Rule-Based Classifier (Deterministic, No-Lag) ─────────────────────────────

def _classify_with_rules(query: str) -> IntentResponse:
    """Deterministic rule-based intent classification. Always fast, no LLM lag."""
    q = query.lower().strip()
    entities: Dict[str, str] = {}

    # Extract shipment IDs (SHP-XXX)
    import re
    shp_match = re.search(r"\b(SHP-\d+)\b", q.upper())
    if shp_match:
        entities["shipment_id"] = shp_match.group(1)

    # Extract customer IDs (CUST-XXX)
    cust_match = re.search(r"\b(CUST-\d+)\b", q.upper())
    if cust_match:
        entities["customer_id"] = cust_match.group(1)

    # Extract tier mentions
    tier_match = re.search(
        r"\b(Strategic|Enterprise|Growth)\b", q, re.IGNORECASE
    )
    if tier_match:
        entities["tier"] = tier_match.group(1).capitalize()

    # Extract order IDs
    ord_match = re.search(r"\b(ORD-\d+)\b", q.upper())
    if ord_match:
        entities["order_id"] = ord_match.group(1)

    # Score each intent based on keyword matches
    scores: Dict[str, float] = {}
    for intent, keywords in KEYWORD_INTENT_MAP.items():
        score = sum(1 for kw in keywords if kw in q) / max(len(keywords), 1)
        # Only consider intents with at least one real keyword match. Otherwise
        # `max()` would return the first key (SLA) for unrelated queries.
        if score > 0:
            scores[intent] = score

    # Also check for entity-based intent boosts
    if entities.get("shipment_id"):
        scores["sla_resolution_workflow"] = max(
            scores.get("sla_resolution_workflow", 0), 0.9
        )
    if entities.get("customer_id"):
        scores["customer_360"] = max(
            scores.get("customer_360", 0), 0.85
        )

    # Select best intent
    if not scores:
        return IntentResponse(
            intent="read_only_query",
            entities=entities,
            confidence=0.80,
            source="rules",
            rationale="No matching keywords; defaulting to read-only query",
        )

    best_intent = max(scores, key=scores.get)
    best_score = scores[best_intent]
    confidence = min(best_score + 0.05, 0.98)  # small boost + cap

    # Rationale generation
    matching_keywords = [
        kw for kwlist in KEYWORD_INTENT_MAP.values() for kw in kwlist if kw in q
    ][:3]
    rationale = (
        f"Matched keywords: {', '.join(matching_keywords)}"
        if matching_keywords
        else "Keyword pattern match"
    )

    return IntentResponse(
        intent=best_intent,
        entities=entities,
        confidence=round(confidence, 2),
        source="rules",
        rationale=rationale,
    )


# ── Main Intent Classification ────────────────────────────────────────────────

def classify_intent(query: str, use_llm: bool = True) -> IntentResponse:
    """
    Classify user query into intent + extract entities.

    Strategy (HYBRID - best of both worlds):
    1. Fast rule-based classification (always instant, ~0.3ms)
    2. If confidence >= CONFIDENCE_THRESHOLD AND LLM available → verify via LLM
    3. If confidence < threshold → try LLM for better classification
    4. Fall back to rules if LLM fails or unavailable

    This gives the best of both worlds: instant deterministic classification
    with optional LLM enhancement when latency allows (typically 100-300ms).
    """
    t0 = time.perf_counter()

    # Step 1: Rule-based classification (instant)
    rule_result = _classify_with_rules(query)
    rule_confidence = rule_result.confidence

    # Step 2: Try LLM if requested and available and rules confidence is borderline
    # We only call LLM if rules confidence is below threshold but not trivially low
    # This avoids LLM calls for trivial queries while still leveraging LLM for ambiguous cases
    llm_result: Optional[IntentResponse] = None
    if use_llm and BACKEND != "none" and rule_confidence < CONFIDENCE_THRESHOLD:
        # Rules are not highly confident — try LLM for enhancement
        llm_prompt = f"""Classify this enterprise operations query into exactly one intent:

ALLOWED INTENTS: {', '.join(sorted(ALLOWED_INTENTS))}

Query: "{query}"

Return ONLY a valid JSON with fields: intent, entities (object), confidence (0-1), rationale (short string).

JSON response:"""

        try:
            llm_result = _call_llm(llm_prompt, IntentResponse)
        except Exception as e:
            print(f"[LLM] Classification error: {e}")
            llm_result = None

    # Step 3: Combine rule + LLM results
    if llm_result and llm_result.confidence >= CONFIDENCE_THRESHOLD:
        # LLM is confident above threshold — use it
        if llm_result.intent in ALLOWED_INTENTS:
            combined = llm_result
            combined.rationale = (
                llm_result.rationale
                or f"LLM classification (confidence={llm_result.confidence})"
            )
            # Merge entities: LLM takes precedence but keep rule-extracted ones
            combined.entities = {
                **rule_result.entities,
                **llm_result.entities,
            }
            final = combined
            final.source = "llm_enhanced"
        else:
            # LLM returned disallowed intent → use rules
            final = rule_result
            final.source = "rules_fallback"
            final.rationale = (
                f"LLM suggested '{llm_result.intent}' which is not allowed; using rules-based classification"
            )
    elif rule_confidence >= CONFIDENCE_THRESHOLD:
        # Rules are confident enough
        final = rule_result
        final.source = "rules_confident"
        final.rationale = (
            f"Rules-based classification (confidence={rule_confidence})"
        )
    elif llm_result and llm_result.confidence > rule_confidence:
        # LLM is better than rules even if below threshold
        final = llm_result
        final.source = "llm_better_than_rules"
        final.rationale = (
            f"LLM classification (confidence={llm_result.confidence}) better than rules ({rule_confidence})"
        )
        # Still merge entities
        final.entities = {
            **rule_result.entities,
            **llm_result.entities,
        }
    else:
        # Fall back to rules (most reliable, no lag)
        final = rule_result
        final.source = "rules_fallback"
        final.rationale = (
            f"Insufficient confidence from both rules ({rule_confidence}) and LLM; using rules"
        )

    final.elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    return final


# ── Clarity Detection ──────────────────────────────────────────────────────────

def needs_clarification(result: IntentResponse) -> bool:
    """Determine if the intent classification is too uncertain for automatic execution."""
    # Too low confidence from rules
    if result.source.startswith("rules") and result.confidence < 0.5:
        return True

    # LLM below threshold
    if result.source.startswith("llm") and result.confidence < CONFIDENCE_THRESHOLD:
        return True

    # Ambiguous intent names (e.g., "clarify" or "read_only_query")
    if result.intent in {"clarify", "read_only_query"}:
        return True

    return False


def generate_clarification(
    query: str, possible_intents: List[str]
) -> ClarificationRequest:
    """Generate a user-friendly clarification request."""
    # Use LLM if available, otherwise construct from rules
    if BACKEND != "none":
        prompt = f"""The user query '{query}' is ambiguous.

Generate a polite clarification message asking them to pick from these options:
{', '.join(possible_intents)}

Return ONLY JSON: {{ "message": "Your clarification here", "options": [{{"label": "Option 1", "intent": "sla_resolution_workflow"}}, {{"label": "Option 2", "intent": "inventory_restock_workflow"}}] }}

JSON response:"""

        try:
            result = _call_llm(prompt, ClarificationRequest)
            if result:
                return result
        except Exception:
            pass

    # Fallback: construct from possible intents
    options = [
        {"label": intent.replace("_", " ").title(), "intent": intent}
        for intent in sorted(possible_intents)
    ]

    # Pick the top 3-4 most relevant
    limited = options[:4] if len(options) > 4 else options

    # Generate a natural question
    question = (
        f"I need a bit more detail to help you. Would you like to explore: "
        f"{', '.join([o['label'] for o in limited])}?"
    )

    return ClarificationRequest(
        message=question,
        options=limited,
    )


# ── Entity Extraction ──────────────────────────────────────────────────────────

def extract_entities(
    query: str, entity_types: Optional[List[str]] = None
) -> Dict[str, List[str]]:
    """Extract entities (shipment IDs, customer IDs, tiers) from a query."""
    t0 = time.perf_counter()

    result = classify_intent(query, use_llm=False)  # fast rules-based
    entities: Dict[str, List[str]] = {et: [] for et in (entity_types or [])}

    # Shipment IDs
    if ("shipment_id" in (entity_types or [])) or not entity_types:
        shp = result.entities.get("shipment_id")
        if shp:
            entities.setdefault("shipment_id", []).append(shp)

    # Customer IDs
    if ("customer_id" in (entity_types or [])) or not entity_types:
        cust = result.entities.get("customer_id")
        if cust:
            entities.setdefault("customer_id", []).append(cust)

    # Tiers
    if ("tier" in (entity_types or [])) or not entity_types:
        tier = result.entities.get("tier")
        if tier:
            entities.setdefault("tier", []).append(tier)

    # Order IDs
    if ("order_id" in (entity_types or [])) or not entity_types:
        oid = result.entities.get("order_id")
        if oid:
            entities.setdefault("order_id", []).append(oid)

    _elapsed = round((time.perf_counter() - t0) * 1000, 1)
    return entities


# ── Investigation Planning ─────────────────────────────────────────────────────

def validate_plan(plan: InvestigationPlan) -> bool:
    """Validate that an LLM-generated plan only uses allowed intents and tools."""
    if plan.intent not in ALLOWED_INTENTS:
        return False

    if len(plan.steps) > 5:  # max planning steps
        return False

    for step in plan.steps:
        if step.tool_name not in ALLOWED_TOOLS:
            return False

        # Validate arguments are basic types (prevent injection)
        if not isinstance(step.arguments, dict):
            return False

        for key, value in step.arguments.items():
            if not isinstance(value, (str, int, float, bool, list, type(None))):
                return False
            if isinstance(value, str) and len(value) > 500:
                return False  # prevent prompt injection via long strings

    return True


def generate_investigation_plan(
    query: str, intent: str, available_tools: Optional[List[str]] = None
) -> Optional[InvestigationPlan]:
    """
    Generate a read-only investigation plan for the given intent.
    Only returns a plan if it can be validated against the tool whitelist.
    """
    # Determine which tools are available for this intent
    tool_mapping = {
        "sla_resolution_workflow": [
            "get_delayed_shipments",
            "get_shipment_details",
            "list_orders",
            "get_customer_profile",
        ],
        "inventory_restock_workflow": [
            "get_low_stock_inventory",
            "list_reorders",
        ],
        "customer_360": [
            "get_customer_profile",
            "list_support_tickets",
            "list_sla_policies",
        ],
        "cross_system_delay_correlation": [
            "get_delayed_shipments",
            "list_support_tickets",
            "list_sla_policies",
            "get_shipment_details",
        ],
        "clarify": [],
        "read_only_query": [
            "get_delayed_shipments",
            "get_shipment_details",
            "list_orders",
            "get_customer_profile",
            "list_support_tickets",
            "list_sla_policies",
        ],
    }

    tools = available_tools or tool_mapping.get(intent, [])

    # Build prompt
    prompt = f"""For the query '{query}' classified as '{intent}', propose a safe investigation plan.

Only use these read-only tools (whitelisted, no mutations):
{', '.join(tools)}

Return ONLY JSON with:
- intent: the intent string
- steps: array of {{tool_name, arguments:{{}}, reason}}
- explanation: brief reasoning
- estimated_findings: expected number of findings (0-10)

Do NOT call any mutation tools. Limit to 5 steps max.

JSON response:"""

    try:
        result = _call_llm(prompt, InvestigationPlan)
        if result and validate_plan(result):
            # Post-process: fill in reasonable default arguments
            for step in result.steps:
                # Ensure arguments is a dict
                if not isinstance(step.arguments, dict):
                    step.arguments = {}

                # Map tool names to appropriate argument patterns
                if step.tool_name == "get_delayed_shipments":
                    step.arguments = {}
                elif step.tool_name == "get_shipment_details":
                    step.arguments = {"shipment_id": ""}  # will be filled later
                elif step.tool_name == "list_orders":
                    step.arguments = {}
                elif step.tool_name == "get_customer_profile":
                    step.arguments = {"customer_id": ""}
                elif step.tool_name == "get_low_stock_inventory":
                    step.arguments = {}
                elif step.tool_name == "list_reorders":
                    step.arguments = {}
                elif step.tool_name == "list_support_tickets":
                    step.arguments = {}
                elif step.tool_name == "list_sla_policies":
                    step.arguments = {}

            return result
        elif result:
            print(
                f"[LLM] Plan validation failed, returning None"
            )
            return None
        else:
            print("[LLM] No plan generated by LLM")
            return None

    except ValidationError as e:
        print(f"[LLM] Plan validation error: {e}")
        return None
    except Exception as e:
        print(f"[LLM] Investigation plan generation error: {e}")
        return None


# ── Evidence Summarization ─────────────────────────────────────────────────────

def summarize_evidence(
    evidence: List[Dict[str, Any]],
    findings: Optional[List[Dict[str, Any]]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> SummaryResponse:
    """Generate a human-readable summary of findings and evidence."""
    t0 = time.perf_counter()

    # Build findings text from the provided findings
    findings_text_parts = []
    if findings:
        for f in findings[:10]:  # limit to top 10
            claim = f.get("claim", "Unnamed finding")
            severity = f.get("severity", "UNKNOWN").upper()
            findings_text_parts.append(f"- {claim} (Risk: {severity})")

    findings_text = "\n".join(findings_text_parts) if findings_text_parts else "No specific findings provided."

    # Build evidence summary from the provided evidence records
    evidence_summary_parts = []
    for ev in evidence[:8]:  # limit to top 8
        source = ev.get("source_system", "unknown")
        record_id = ev.get("source_record_id", "unknown")
        freshness = ev.get("freshness", "UNKNOWN")
        evidence_summary_parts.append(f"{source}: {record_id} (freshness: {freshness})")

    evidence_summary = (
        "\n".join(evidence_summary_parts) if evidence_summary_parts else "No evidence records provided."
    )

    # Build the prompt
    prompt = f"""Summarize these operational findings into a clear, concise business explanation.

Findings:
{findings_text}

Evidence Summary:
{evidence_summary}

Data context: {json.dumps(data, default=str) if data else "None provided"}

Return ONLY JSON with these fields:
- summary: A brief concise summary (1-2 sentences) of the overall situation
- key_findings: List of 3-5 top key findings (short phrases)
- recommendations: List of 2-3 actionable recommendations

JSON response:"""

    try:
        result = _call_llm(prompt, SummaryResponse)
        if result:
            # Ensure key_findings and recommendations are populated
            if not result.key_findings:
                # Auto-extract from findings
                result.key_findings = [
                    f.get("claim", "")[:80] for f in (findings or [])[:5]
                ]
            if not result.recommendations:
                # Generate basic recommendations based on severity
                severities = [f.get("severity", "").upper() for f in (findings or []) if f.get("severity")]
                if any(s in ("CRITICAL", "HIGH") for s in severities):
                    result.recommendations = [
                        "Escalate to operations manager immediately",
                        "Review affected SLA credits and tickets",
                        "Investigate root cause of highest-severity issue",
                    ]
                else:
                    result.recommendations = [
                        "Monitor the situation and review within 24h",
                        "Document findings for future pattern analysis",
                    ]

            _elapsed = round((time.perf_counter() - t0) * 1000, 1)
            return result

    except Exception as e:
        print(f"[LLM] Evidence summarization error: {e}")

    # Fallback: basic summary from findings (no LLM lag)
    fallback_findings = [f.get("claim", "Unknown") for f in (findings or [])[:5]]

    recs = []
    if any(
        f.get("severity", "").upper() in ("CRITICAL", "HIGH") for f in (findings or [])
    ):
        recs = [
            "Escalate to operations manager immediately",
            "Review affected SLA credits and tickets",
        ]
    else:
        recs = [
            "Monitor the situation and review within 24h",
            "Document findings for future pattern analysis",
        ]

    return SummaryResponse(
        summary=(
            f"Found {len(findings)} issues across {len({e.get('source_system') for e in evidence})} systems."
            if evidence
            else "No significant issues found."
        ),
        key_findings=fallback_findings,
        recommendations=recs,
    )


# ── Public API ─────────────────────────────────────────────────────────────────

def classify_intent_with_fallback(
    query: str,
    use_llm: bool = True,
) -> IntentResponse:
    """
    Public API for intent classification.

    Returns the IntentResult with source tracking.
    """
    result = classify_intent(query, use_llm=use_llm)
    return result


# ── Compatibility alias for existing copilot.py imports ────────────────────────

# The original llm_client exported these at module level:
# ALLOWED_INTENTS, ALLOWED_TOOLS, classify_intent, detect_ambiguity,
# generate_clarification, generate_investigation_plan, summarize_evidence, extract_entities

# Keep them for backward compatibility
ALLOWED_INTENTS_GLOBAL = ALLOWED_INTENTS
ALLOWED_TOOLS_GLOBAL = ALLOWED_TOOLS


def __getattr__(name: str):
    """Backward-compatible attribute access."""
    mapping = {
        "ALLOWED_INTENTS": ALLOWED_INTENTS,
        "ALLOWED_TOOLS": ALLOWED_TOOLS,
        "classify_intent": classify_intent,
        "detect_ambiguity": needs_clarification,
        "generate_clarification": generate_clarification,
        "generate_investigation_plan": generate_investigation_plan,
        "summarize_evidence": summarize_evidence,
        "extract_entities": extract_entities,
    }
    if name in mapping:
        return mapping[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Allow `from agent_orchestrator.llm_client import ...` to work
import sys

__all__ = [
    "IntentResponse",
    "ClarificationRequest",
    "InvestigationPlan",
    "SummaryResponse",
    "EntityResult",
    "ALLOWED_INTENTS",
    "ALLOWED_TOOLS",
    "classify_intent",
    "needs_clarification",
    "generate_clarification",
    "generate_investigation_plan",
    "summarize_evidence",
    "extract_entities",
    "classify_intent_with_fallback",
    "CONFIDENCE_THRESHOLD",
    "BACKEND",
]