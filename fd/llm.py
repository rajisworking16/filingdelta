"""The only model client: embeddings and generation.

- Embeddings: always local Ollama (`nomic-embed-text`). nomic expects a task prefix:
  `search_document: ` for stored text, `search_query: ` for questions. We call
  POST {OLLAMA_HOST}/api/embed with a batch `input` list and `truncate: false`, so an
  over-long chunk raises instead of being silently cut.
- Generation: local Ollama (`qwen2.5:7b`) by default, temperature 0 and a fixed seed.
  Groq (free tier) is an optional fallback for generation only, used only when
  GROQ_API_KEY is set AND the caller asks for it. Never Groq for embeddings.

No paid APIs. Unit tests mock this module; tests that hit real Ollama are marked
`@pytest.mark.ollama` and skipped in CI.
"""

from __future__ import annotations

import os

import httpx

from fd import config

PREFIX = {"document": "search_document: ", "query": "search_query: "}


class LLMError(RuntimeError):
    pass


def embed(texts: list[str], kind: str = "document", model: str | None = None) -> list[list[float]]:
    """Embed a batch of texts with the nomic task prefix for `kind` ('document' or 'query')."""
    if kind not in PREFIX:
        raise ValueError(f"kind must be 'document' or 'query', got {kind!r}")
    if not texts:
        return []
    payload = {"model": model or config.EMBED_MODEL, "input": [PREFIX[kind] + t for t in texts], "truncate": False}
    try:
        resp = httpx.post(f"{config.OLLAMA_HOST}/api/embed", json=payload, timeout=600)
    except httpx.TransportError as exc:
        raise LLMError(f"Ollama not reachable at {config.OLLAMA_HOST}: {exc}. Is the Ollama app running?") from exc
    if resp.status_code != 200:
        raise LLMError(f"Ollama embed failed ({resp.status_code}): {resp.text[:300]}")
    vectors = resp.json()["embeddings"]
    if len(vectors) != len(texts) or any(len(v) != config.EMBED_DIM for v in vectors):
        raise LLMError(f"unexpected embedding shape from {payload['model']}")
    return vectors


def generate(
    prompt: str, system: str = "", *, json_mode: bool = True, backend: str = "ollama", model: str | None = None
) -> str:
    """Generate text. backend='ollama' (default) or 'groq' (only if GROQ_API_KEY is set)."""
    if backend == "groq":
        return _generate_groq(prompt, system, json_mode=json_mode)
    if backend != "ollama":
        raise ValueError(f"unknown backend {backend!r}")
    payload = {
        "model": model or config.GEN_MODEL,
        "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": config.GEN_TEMPERATURE, "seed": config.GEN_SEED},
    }
    if json_mode:
        payload["format"] = "json"
    try:
        resp = httpx.post(f"{config.OLLAMA_HOST}/api/chat", json=payload, timeout=600)
    except httpx.TransportError as exc:
        raise LLMError(f"Ollama not reachable at {config.OLLAMA_HOST}: {exc}") from exc
    if resp.status_code != 200:
        raise LLMError(f"Ollama generate failed ({resp.status_code}): {resp.text[:300]}")
    return resp.json()["message"]["content"]


def _generate_groq(prompt: str, system: str, *, json_mode: bool) -> str:
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        raise LLMError("Groq backend requested but GROQ_API_KEY is not set")
    payload = {
        "model": config.GROQ_MODEL,
        "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}],
        "temperature": 0,
        "seed": config.GEN_SEED,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    resp = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        json=payload,
        headers={"Authorization": f"Bearer {key}"},
        timeout=120,
    )
    if resp.status_code != 200:
        raise LLMError(f"Groq generate failed ({resp.status_code}): {resp.text[:300]}")
    return resp.json()["choices"][0]["message"]["content"]
