"""Agent-to-agent messaging.

A small, honest protocol: typed performatives, an explicit sender/recipient, a
reply pointer, and a persisted transcript. The agent cards are exposed over HTTP
so an external caller can discover what each specialist does.

This is not a claim of conformance with any published A2A specification. It is a
real message bus with a real transcript, which is what the council needs.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional, Sequence

from . import memory
from .specialists import AGENT_CARDS
from .types import AgentCard, MessageEnvelope

PERFORMATIVES = ("REQUEST", "INFORM", "CRITIQUE", "AGREE", "DISAGREE", "PROPOSE")


def agent_cards() -> List[Dict[str, Any]]:
    cards: List[AgentCard] = list(AGENT_CARDS.values())
    return [card.model_dump() for card in cards]


class MessageBus:
    """Persists every message and keeps an in-memory view for the current run."""

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self._sent: List[MessageEnvelope] = []

    def send(
        self,
        *,
        sender: str,
        recipient: str,
        performative: str,
        content: Dict[str, Any],
        in_reply_to: Optional[str] = None,
        round_number: int = 0,
    ) -> MessageEnvelope:
        if performative not in PERFORMATIVES:
            raise ValueError(f"Unknown performative '{performative}'")
        message_id = f"MSG-{uuid.uuid4().hex[:10].upper()}"
        envelope = MessageEnvelope(
            message_id=message_id,
            run_id=self.run_id,
            sender=sender,
            recipient=recipient,
            performative=performative,
            in_reply_to=in_reply_to,
            content=content,
            round=round_number,
            created_at=memory._now(),
        )
        memory.append_message(
            run_id=self.run_id,
            sender=sender,
            recipient=recipient,
            performative=performative,
            content=content,
            in_reply_to=in_reply_to,
            round_number=round_number,
            message_id=message_id,
        )
        self._sent.append(envelope)
        return envelope

    def broadcast(
        self,
        *,
        sender: str,
        recipients: Sequence[str],
        performative: str,
        content: Dict[str, Any],
        round_number: int = 0,
    ) -> List[MessageEnvelope]:
        return [
            self.send(
                sender=sender,
                recipient=recipient,
                performative=performative,
                content=content,
                round_number=round_number,
            )
            for recipient in recipients
        ]

    @property
    def transcript(self) -> List[Dict[str, Any]]:
        return [envelope.model_dump() for envelope in self._sent]
