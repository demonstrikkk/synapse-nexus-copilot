from __future__ import annotations

from agent_orchestrator.intelligence.intent import classify


class _StubRefinement:
    def __init__(self, **kwargs):
        self.intent = kwargs["intent"]
        self.confidence = kwargs["confidence"]
        self.entities = kwargs.get("entities", {})
        self.objective = kwargs.get("objective", "")
        self.missing_information = kwargs.get("missing_information", [])
        self.ambiguity = kwargs.get("ambiguity", [])
        self.requires_clarification = kwargs.get("requires_clarification", False)
        self.rationale = kwargs.get("rationale", "")


class _StubLLM:
    """Returns whatever the test wants, regardless of the prompt."""

    enabled = True

    def __init__(self, payload):
        self.payload = payload

    def complete_json(self, **_kwargs):
        return self.payload


def test_model_cannot_veto_a_fully_specified_request():
    """Regression: a model that asks for clarification must not block a clear query."""
    llm = _StubLLM(
        _StubRefinement(
            intent="fulfilment_investigation",
            confidence=0.9,
            requires_clarification=True,
            missing_information=["which customer?"],
            objective="Investigate the delay.",
        )
    )

    result = classify("Escalate issue 1, the rotor order is still unresolved.", llm)

    assert result.intent == "support_escalation"
    assert result.requires_clarification is False
    assert any("deterministic baseline kept" in note for note in result.ambiguity)


def test_model_may_refine_an_unclear_request():
    llm = _StubLLM(
        _StubRefinement(
            intent="support_escalation",
            confidence=0.7,
            objective="Look at the complaint.",
        )
    )

    result = classify("The thing they complained about is still not sorted.", llm)

    assert result.intent == "support_escalation"
