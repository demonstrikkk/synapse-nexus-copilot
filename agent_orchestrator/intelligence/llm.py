"""Provider-agnostic LLM access with strict structured output.

The model is allowed to interpret language and draft prose. It is never the
authority for authorization, arithmetic, SLA rules, approvals, idempotency or
mutation execution. Every invocation is recorded with hashes and latency.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any, Optional, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ..config import LLMConfig
from ..persistence import repository

T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(RuntimeError):
    pass


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _extract_json(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("Model response did not contain a JSON object")
    return text[start : end + 1]


class LLMClient:
    def __init__(
        self,
        config: LLMConfig,
        *,
        fallback: Optional[LLMConfig] = None,
        max_retries: int = 1,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.config = config
        self.fallback = fallback
        self.max_retries = max(0, max_retries)
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return self.config.enabled or bool(self.fallback and self.fallback.enabled)

    def _configs(self) -> list[LLMConfig]:
        """Primary first, then the fallback provider (e.g. Groq → SIE)."""
        configs = [self.config] if self.config.enabled else []
        if self.fallback and self.fallback.enabled and self.fallback != self.config:
            configs.append(self.fallback)
        return configs

    def _post(self, cfg: LLMConfig, system: str, user: str) -> tuple[str, dict]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if cfg.provider == "anthropic":
            base = cfg.base_url or "https://api.anthropic.com"
            url = f"{base.rstrip('/')}/v1/messages"
            headers.update({"x-api-key": cfg.api_key, "anthropic-version": "2023-06-01"})
            body = {
                "model": cfg.model,
                "max_tokens": cfg.max_output_tokens,
                "temperature": 0,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            }
        elif cfg.provider == "openai":
            base = cfg.base_url or "https://api.openai.com/v1"
            url = f"{base.rstrip('/')}/chat/completions"
            headers["Authorization"] = f"Bearer {cfg.api_key}"
            body = {
                "model": cfg.model,
                "temperature": 0,
                "max_tokens": cfg.max_output_tokens,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        else:
            raise LLMUnavailable(f"Unsupported LLM provider '{cfg.provider}'")

        with httpx.Client(timeout=cfg.timeout_seconds, transport=self._transport) as client:
            response = client.post(url, headers=headers, json=body)
        if response.status_code >= 400:
            raise LLMUnavailable(f"LLM HTTP {response.status_code}: {response.text[:400]}")
        payload = response.json()
        if cfg.provider == "anthropic":
            blocks = payload.get("content") or []
            text = "".join(block.get("text", "") for block in blocks if isinstance(block, dict))
        else:
            choices = payload.get("choices") or []
            text = (choices[0].get("message") or {}).get("content", "") if choices else ""
        if not text:
            raise LLMUnavailable("LLM returned an empty response")
        usage = payload.get("usage") or {}
        return text, {
            "prompt_tokens": int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
            "total_tokens": int(usage.get("total_tokens") or 0),
        }

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema: Type[T],
        purpose: str,
        investigation_id: Optional[str] = None,
        usage_out: Optional[dict] = None,
    ) -> Optional[T]:
        """Return validated structured output, or ``None`` when unavailable.

        ``usage_out`` is an optional dict the caller can pass to receive the
        provider-reported token counts for the successful call.
        """
        if not self.enabled:
            return None
        request_text = system + "\n" + user
        request_hash = _hash(request_text)
        for cfg in self._configs():
            for attempt in range(self.max_retries + 1):
                started = time.perf_counter()
                try:
                    raw, usage = self._post(cfg, system, user)
                    parsed = json.loads(_extract_json(raw))
                    validated = schema.model_validate(parsed)
                    if usage_out is not None:
                        usage_out.clear()
                        usage_out.update(usage)
                        usage_out["provider"] = cfg.provider
                        usage_out["model"] = cfg.model
                    repository.record_model_invocation(
                        investigation_id=investigation_id,
                        provider=cfg.provider,
                        model=cfg.model,
                        purpose=purpose,
                        request_hash=request_hash,
                        response_hash=_hash(raw),
                        latency_ms=round((time.perf_counter() - started) * 1000, 1),
                        status="SUCCESS",
                    )
                    return validated
                except (LLMUnavailable, ValueError, ValidationError) as exc:
                    last_error = str(exc)[:500]
                    repository.record_model_invocation(
                        investigation_id=investigation_id,
                        provider=cfg.provider,
                        model=cfg.model,
                        purpose=purpose,
                        request_hash=request_hash,
                        response_hash=None,
                        latency_ms=round((time.perf_counter() - started) * 1000, 1),
                        status="FAILED",
                        error=last_error,
                    )
        return None
