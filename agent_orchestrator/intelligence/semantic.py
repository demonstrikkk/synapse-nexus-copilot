"""Semantic intent assist backed by Superlinked SIE embeddings.

The deterministic classifier in :mod:`intent` is the authority. This module only
helps when the keyword baseline comes back empty or weak — the case where a
paraphrase ("what is holding up the Apex shipment?") would otherwise be rejected
as ``unknown`` and the caller would have to pay for a generation call.

It embeds the query with ``BAAI/bge-m3`` and compares it against a small, fixed
set of intent exemplars. It returns an *intent label and a similarity score*
only. It never extracts or invents identifiers, and it never overrides a
confident deterministic match.

Everything degrades quietly: a missing key, a cold-start 503, a timeout, or a
malformed response returns ``None`` and the deterministic result stands.
"""
from __future__ import annotations

import hashlib
import math
import time
from typing import Dict, List, Optional, Sequence, Tuple

import httpx

from ..config import SIEConfig
from ..persistence import repository

# A paraphrase of each supported intent. Kept short and operational: these are
# anchors, not training data, and they are stable so the centroids are stable.
INTENT_EXEMPLARS: Dict[str, Tuple[str, ...]] = {
    "fulfilment_investigation": (
        "Why is the customer order late?",
        "What is holding up this shipment and when will it arrive?",
        "Trace the delivery delay on a sales order.",
        "Is the customer order on schedule or delayed?",
    ),
    "inventory_procurement": (
        "Which products are running low on stock?",
        "What do we need to reorder or replenish?",
        "Is there a shortage of a part we sell?",
        "Should we raise a purchase order with the supplier?",
    ),
    "customer_360": (
        "Give me the complete picture of this account.",
        "Show everything we know about a customer.",
        "Summarise this client across orders and support.",
        "Account overview for a company.",
    ),
    "support_escalation": (
        "Should this support issue be escalated?",
        "The customer complaint is still unresolved.",
        "Escalate the open ticket to the operations team.",
        "Is this support case breaching its SLA?",
    ),
}

# Only assist when the keyword baseline is genuinely unsure.
ASSIST_BELOW_CONFIDENCE = 0.5
# Below this cosine similarity the match is noise and is discarded.
MIN_SIMILARITY = 0.45
# Blended confidence ceiling: an embedding match alone never claims certainty.
MAX_ASSISTED_CONFIDENCE = 0.72


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalise(vector: Sequence[float]) -> List[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm <= 0:
        return [0.0 for _ in vector]
    return [value / norm for value in vector]


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


class SemanticIndex:
    """Embeds intent exemplars once, then scores queries against them."""

    def __init__(
        self,
        config: SIEConfig,
        *,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.config = config
        self._transport = transport
        self._cache: Dict[str, List[float]] = {}
        self._centroids: Optional[Dict[str, List[float]]] = None

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    # ── transport ───────────────────────────────────────────────────────────
    def _post_encode(self, texts: List[str]) -> Optional[List[List[float]]]:
        url = f"{self.config.base_url}/v1/encode/{self.config.encode_model}"
        payload = {
            "items": [{"id": str(i), "text": text} for i, text in enumerate(texts)],
            "params": {"output_types": ["dense"]},
        }
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        for attempt in range(3):
            started = time.perf_counter()
            try:
                with httpx.Client(
                    timeout=self.config.timeout_seconds,
                    transport=self._transport,
                ) as client:
                    response = client.post(url, json=payload, headers=headers)
                if response.status_code in (429, 503):
                    # Documented cold-start behaviour: honour Retry-After.
                    hint = response.headers.get("Retry-After", "")
                    wait = float(hint) if hint.replace(".", "", 1).isdigit() else 2.0 * (attempt + 1)
                    repository.record_model_invocation(
                        investigation_id=None,
                        provider="sie",
                        model=self.config.encode_model,
                        purpose="intent_embedding",
                        request_hash=_hash("\n".join(texts)),
                        response_hash=None,
                        latency_ms=round((time.perf_counter() - started) * 1000, 1),
                        status="RETRY",
                        error=f"HTTP {response.status_code}",
                    )
                    time.sleep(min(wait, 30.0))
                    continue
                if response.status_code != 200:
                    return None
                items = response.json().get("items") or []
                vectors: List[List[float]] = []
                for item in items:
                    dense = item.get("dense") or {}
                    vector = dense.get("values") or dense.get("vector") or []
                    if not vector:
                        return None
                    vectors.append([float(value) for value in vector])
                if len(vectors) != len(texts):
                    return None
                repository.record_model_invocation(
                    investigation_id=None,
                    provider="sie",
                    model=self.config.encode_model,
                    purpose="intent_embedding",
                    request_hash=_hash("\n".join(texts)),
                    response_hash=_hash(str(len(vectors)) + str(len(vectors[0]))),
                    latency_ms=round((time.perf_counter() - started) * 1000, 1),
                    status="SUCCESS",
                )
                return vectors
            except (httpx.HTTPError, ValueError, KeyError):
                return None
        return None

    def embed(self, texts: List[str]) -> Optional[List[List[float]]]:
        missing = [text for text in texts if _hash(text) not in self._cache]
        if missing:
            vectors = self._post_encode(missing)
            if vectors is None:
                return None
            for text, vector in zip(missing, vectors):
                self._cache[_hash(text)] = _normalise(vector)
        return [self._cache[_hash(text)] for text in texts]

    # ── scoring ─────────────────────────────────────────────────────────────
    def centroids(self) -> Optional[Dict[str, List[float]]]:
        if self._centroids is not None:
            return self._centroids
        labels: List[str] = []
        texts: List[str] = []
        for intent, exemplars in INTENT_EXEMPLARS.items():
            for exemplar in exemplars:
                labels.append(intent)
                texts.append(exemplar)
        vectors = self.embed(texts)
        if vectors is None:
            return None
        summed: Dict[str, List[float]] = {}
        counts: Dict[str, int] = {}
        for label, vector in zip(labels, vectors):
            if label not in summed:
                summed[label] = [0.0] * len(vector)
                counts[label] = 0
            summed[label] = [a + b for a, b in zip(summed[label], vector)]
            counts[label] += 1
        self._centroids = {
            label: _normalise([value / counts[label] for value in summed[label]])
            for label in summed
        }
        return self._centroids

    def best_intent(self, query: str) -> Optional[Tuple[str, float]]:
        centroids = self.centroids()
        if not centroids:
            return None
        vector = self.embed([query])
        if not vector:
            return None
        scores = {
            label: _cosine(vector[0], centroid) for label, centroid in centroids.items()
        }
        label = max(scores, key=scores.get)
        return label, round(scores[label], 4)


def assist(
    query: str,
    baseline_intent: str,
    baseline_confidence: float,
    index: Optional[SemanticIndex],
) -> Optional[Dict[str, object]]:
    """Return an intent refinement, or ``None`` when the baseline already holds.

    The caller merges only ``intent``, ``confidence`` and ``rationale``. Entities,
    clarification flags, and objectives stay with the deterministic path and the
    validated model refinement.
    """
    if index is None or not index.enabled:
        return None
    if baseline_intent != "unknown" and baseline_confidence >= ASSIST_BELOW_CONFIDENCE:
        return None
    match = index.best_intent(query)
    if not match:
        return None
    label, similarity = match
    if similarity < MIN_SIMILARITY:
        return None
    return {
        "intent": label,
        "confidence": round(min(MAX_ASSISTED_CONFIDENCE, similarity), 3),
        "similarity": similarity,
        "rationale": (
            "Keyword baseline was inconclusive; intent chosen by embedding similarity "
            f"to curated exemplars ({label}, cosine {similarity:.3f}). No identifiers "
            "were extracted or inferred by this step."
        ),
    }
