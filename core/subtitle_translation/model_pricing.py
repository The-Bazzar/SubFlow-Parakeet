"""Lightweight LLM token cost estimation inspired by pydantic/genai-prices & LiteLLM.

Computes estimated USD cost from ``(model, prompt_tokens, completion_tokens,
cache_read_tokens)`` using a curated offline rate table (USD per 1M tokens)
with prefix/suffix normalization so provider prefixes (``openai/``,
``anthropic/``, ``deepseek/``) resolve cleanly without external network calls.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelRate:
    """USD price per 1,000,000 tokens."""

    input_per_m: float
    output_per_m: float
    cache_read_per_m: float


# Curated nominal public API rates (USD per 1M tokens). Order matters: more specific prefixes first.
_MODEL_RATES: tuple[tuple[str, ModelRate], ...] = (
    ("deepseek-reasoner", ModelRate(0.55, 2.19, 0.14)),
    ("deepseek-r1", ModelRate(0.55, 2.19, 0.14)),
    ("deepseek-chat", ModelRate(0.27, 1.10, 0.07)),
    ("deepseek-v3", ModelRate(0.27, 1.10, 0.07)),
    ("gpt-5-mini", ModelRate(0.25, 2.00, 0.025)),
    ("gpt-5-nano", ModelRate(0.05, 0.40, 0.005)),
    ("gpt-5", ModelRate(1.25, 10.00, 0.125)),
    ("gpt-4.1-nano", ModelRate(0.10, 0.40, 0.025)),
    ("gpt-4.1-mini", ModelRate(0.40, 1.60, 0.10)),
    ("gpt-4.1", ModelRate(2.00, 8.00, 0.50)),
    ("gpt-4o-mini", ModelRate(0.15, 0.60, 0.075)),
    ("gpt-4o", ModelRate(2.50, 10.00, 1.25)),
    ("o3-mini", ModelRate(1.10, 4.40, 0.55)),
    ("o4-mini", ModelRate(1.10, 4.40, 0.275)),
    ("gemini-2.5-flash-lite", ModelRate(0.10, 0.40, 0.025)),
    ("gemini-2.5-flash", ModelRate(0.30, 2.50, 0.075)),
    ("gemini-2.5-pro", ModelRate(1.25, 10.00, 0.3125)),
    ("gemini-2.0-flash", ModelRate(0.10, 0.40, 0.025)),
    ("claude-opus-4", ModelRate(15.00, 75.00, 1.50)),
    ("claude-sonnet-4", ModelRate(3.00, 15.00, 0.30)),
    ("claude-3-7-sonnet", ModelRate(3.00, 15.00, 0.30)),
    ("claude-3.7-sonnet", ModelRate(3.00, 15.00, 0.30)),
    ("claude-3-5-sonnet", ModelRate(3.00, 15.00, 0.30)),
    ("claude-3.5-sonnet", ModelRate(3.00, 15.00, 0.30)),
    ("claude-3-5-haiku", ModelRate(0.80, 4.00, 0.08)),
    ("claude-3.5-haiku", ModelRate(0.80, 4.00, 0.08)),
    ("qwen3-max", ModelRate(1.20, 6.00, 0.30)),
    ("qwen-plus", ModelRate(0.40, 1.20, 0.10)),
)


def lookup_model_rate(model: str) -> ModelRate | None:
    """Resolve a nominal ``ModelRate`` for ``model``, ignoring vendor prefixes and ``:free``/date tags."""
    raw = str(model or "").strip().lower()
    if not raw:
        return None
    if raw.endswith(":free"):
        return ModelRate(0.0, 0.0, 0.0)
    tail = raw.rsplit("/", 1)[-1].split(":", 1)[0]
    for prefix, rate in _MODEL_RATES:
        if tail == prefix or tail.startswith(prefix + "-") or tail.startswith(prefix + "."):
            return rate
    return None


def estimate_usage_cost_usd(
    model: str,
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float | None:
    """Return estimated USD cost (rounded to 6 decimals), or None when model pricing is unknown."""
    rate = lookup_model_rate(model)
    if rate is None:
        return None
    prompt = max(0, int(prompt_tokens or 0))
    completion = max(0, int(completion_tokens or 0))
    cached = max(0, min(prompt, int(cache_read_tokens or 0))) if prompt > 0 else max(0, int(cache_read_tokens or 0))
    uncached = max(0, prompt - cached)
    usd = (
        uncached * rate.input_per_m
        + cached * rate.cache_read_per_m
        + completion * rate.output_per_m
    ) / 1_000_000.0
    return round(usd, 6)


__all__ = [
    "ModelRate",
    "estimate_usage_cost_usd",
    "lookup_model_rate",
]
