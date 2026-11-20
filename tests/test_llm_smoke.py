"""Ollama smoke test: a real call must return JSON that validates against a Pydantic schema.

Skipped (with the reason shown) if the server is down or the model isn't pulled.
"""

from typing import Literal

import pytest
from pydantic import BaseModel

from evident.config import load_config
from evident.llm import chat_structured, is_server_up, model_available
from evident.models import LLMCaseOutput

CFG = load_config()

pytestmark = [
    pytest.mark.ollama,
    pytest.mark.skipif(not is_server_up(CFG.llm.host),
                       reason=f"Ollama server not reachable at {CFG.llm.host}"),
    pytest.mark.skipif(not model_available(CFG.llm.host, CFG.llm.model),
                       reason=f"model {CFG.llm.model} not pulled"),
]


class Capital(BaseModel):
    country: str
    capital: str
    confidence: Literal["low", "medium", "high"]


def test_simple_schema_valid_json():
    resp = chat_structured(
        [{"role": "user", "content": "What is the capital of France? Answer as JSON."}],
        Capital, CFG.llm, temperature=0.0, seed=CFG.seed,
    )
    assert isinstance(resp.parsed, Capital)
    assert resp.parsed.capital.lower() == "paris"
    assert resp.latency_ms > 0 and resp.completion_tokens


def test_nested_case_schema_valid_json():
    """The schema M1 actually uses (nested $defs, Literal enums)."""
    msg = ("Declarations: Q_DIABETES: no.\n"
           "=== doc_id: T-D1 | doc_type: lab_report ===\nHbA1c 9.1 %\n=== end T-D1 ===\n"
           "Return findings and a verdict.")
    resp = chat_structured([{"role": "user", "content": msg}], LLMCaseOutput, CFG.llm,
                           temperature=0.0, seed=CFG.seed)
    assert isinstance(resp.parsed, LLMCaseOutput)
