"""Thin Ollama wrapper: structured output, retries, timing, token counts.

Retry policy: only transport errors (connection, timeout, server error) are
retried. A response that fails schema validation is raised as
SchemaValidationError with the raw text attached, so callers can record it —
retrying with the same seed would just reproduce it, and silently retrying with
a different seed would hide the failure rate.
"""

import time
from dataclasses import dataclass
from typing import Generic, TypeVar

import httpx
import ollama
from pydantic import BaseModel, ValidationError

from evident.config import LLMConfig

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Transport-level failure after all retries."""


class SchemaValidationError(Exception):
    def __init__(self, message: str, raw: str, latency_ms: int):
        super().__init__(message)
        self.raw = raw
        self.latency_ms = latency_ms


@dataclass
class LLMResponse(Generic[T]):
    parsed: T
    raw: str
    latency_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None
    attempts: int


def is_server_up(host: str, timeout_s: float = 2.0) -> bool:
    try:
        return httpx.get(f"{host}/api/version", timeout=timeout_s).status_code == 200
    except httpx.HTTPError:
        return False


def server_version(host: str) -> str | None:
    try:
        return httpx.get(f"{host}/api/version", timeout=2.0).json().get("version")
    except (httpx.HTTPError, ValueError):
        return None


def model_available(host: str, model: str) -> bool:
    try:
        names = {m.model for m in ollama.Client(host=host).list().models}
    except (httpx.HTTPError, ollama.ResponseError, ConnectionError):
        return False
    return model in names or f"{model}:latest" in names


def chat_structured(
    messages: list[dict[str, str]],
    schema: type[T],
    cfg: LLMConfig,
    *,
    temperature: float | None = None,
    seed: int | None = None,
) -> LLMResponse[T]:
    """Call Ollama with `format=<JSON schema>` and validate the reply against `schema`."""
    client = ollama.Client(host=cfg.host, timeout=cfg.timeout_s)
    options = {
        "temperature": cfg.temperature if temperature is None else temperature,
        "num_ctx": cfg.num_ctx,
    }
    if cfg.num_predict is not None:
        options["num_predict"] = cfg.num_predict
    if seed is not None:
        options["seed"] = seed

    last_err: Exception | None = None
    for attempt in range(1, cfg.max_retries + 2):
        start = time.perf_counter()
        try:
            resp = client.chat(
                model=cfg.model,
                messages=messages,
                format=schema.model_json_schema(),
                options=options,
            )
        except (httpx.HTTPError, ollama.ResponseError, ConnectionError) as e:
            last_err = e
            continue
        latency_ms = int((time.perf_counter() - start) * 1000)
        raw = resp.message.content or ""
        try:
            parsed = schema.model_validate_json(raw)
        except ValidationError as e:
            raise SchemaValidationError(str(e), raw=raw, latency_ms=latency_ms) from e
        return LLMResponse(
            parsed=parsed,
            raw=raw,
            latency_ms=latency_ms,
            prompt_tokens=resp.prompt_eval_count,
            completion_tokens=resp.eval_count,
            attempts=attempt,
        )
    raise LLMError(f"Ollama call failed after {cfg.max_retries + 1} attempts: {last_err}")
