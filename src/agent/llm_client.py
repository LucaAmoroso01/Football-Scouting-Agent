from __future__ import annotations

import time
from typing import Protocol, TypeVar

from pydantic import BaseModel

from configs.settings import settings

T = TypeVar("T", bound=BaseModel)

_RETRYABLE_STATUS_MARKERS = ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "404", "NOT_FOUND")


def _is_retryable_or_unavailable(exc: Exception) -> bool:
    msg = str(exc)
    return any(marker in msg for marker in _RETRYABLE_STATUS_MARKERS)


class LLMClientProtocol(Protocol):
    """Minimal LLM interface so the agent layer is cleanly testable with mocks."""

    model_name: str

    def generate_text(self, system_instruction: str, prompt: str, temperature: float = 0.2) -> str:
        """Generate a grounded text/markdown response."""
        ...

    def generate_structured(
        self,
        system_instruction: str,
        prompt: str,
        response_schema: type[T],
        temperature: float = 0.0,
    ) -> T:
        """Generate a validated Pydantic object using Structured Output."""
        ...


class GeminiClient:
    """Google Gemini API wrapper with automatic retry and model fallback on 503/429/404."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        fallback_models: list[str] | None = None,
        retry_delay_seconds: float = 1.2,
    ) -> None:
        resolved_key = api_key or settings.gemini_api_key
        if not resolved_key or resolved_key == "your_gemini_api_key_here":
            raise ValueError(
                "GEMINI_API_KEY is not configured. Copy .env.example to .env and set your key, "
                "or enter an API key in the Scouting Assistant sidebar."
            )

        from google import genai

        deprecated_models = {"gemini-2.5-flash", "gemini-2.0-flash"}
        primary = model_name or settings.gemini_model
        if primary in deprecated_models:
            primary = "gemini-3.5-flash-lite"
        fallbacks = fallback_models if fallback_models is not None else list(settings.gemini_fallback_models)
        # Deduplicate while preserving order
        self.model_chain: list[str] = list(dict.fromkeys([primary, *fallbacks]))
        self.model_name: str = primary
        self.retry_delay_seconds = retry_delay_seconds
        self._client = genai.Client(api_key=resolved_key)

    def _call_with_fallback(self, fn):
        last_exc: Exception | None = None
        for idx, candidate_model in enumerate(self.model_chain):
            attempts = 2 if idx == 0 else 1
            for attempt in range(attempts):
                try:
                    result = fn(candidate_model)
                    self.model_name = candidate_model
                    return result
                except Exception as exc:
                    last_exc = exc
                    if not _is_retryable_or_unavailable(exc):
                        raise
                    # Brief backoff only before retrying the same model on transient 503/429
                    if attempt == 0 and attempts > 1 and ("503" in str(exc) or "429" in str(exc)):
                        time.sleep(self.retry_delay_seconds)
                    else:
                        break
        assert last_exc is not None
        raise last_exc

    def generate_text(self, system_instruction: str, prompt: str, temperature: float = 0.2) -> str:
        from google.genai import types

        def _invoke(model: str) -> str:
            response = self._client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=temperature,
                ),
            )
            return (response.text or "").strip()

        return self._call_with_fallback(_invoke)

    def generate_structured(
        self,
        system_instruction: str,
        prompt: str,
        response_schema: type[T],
        temperature: float = 0.0,
    ) -> T:
        from google.genai import types

        def _invoke(model: str) -> T:
            response = self._client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=response_schema,
                    temperature=temperature,
                ),
            )
            raw_text = (response.text or "").strip()
            if not raw_text:
                raise ValueError("Gemini returned an empty structured response.")
            return response_schema.model_validate_json(raw_text)

        return self._call_with_fallback(_invoke)
