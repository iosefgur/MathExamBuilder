"""Local Hebrew/multilingual embeddings via Ollama (bge-m3, 1024 dims)."""

from __future__ import annotations

import httpx

from mathexam.config import get_settings

EMBED_DIM = 1024


def embed(texts: list[str]) -> list[list[float]]:
    """Embed a batch of texts with Ollama's /api/embed endpoint."""
    s = get_settings()
    resp = httpx.post(
        f"{s.ollama_url}/api/embed",
        json={"model": s.embed_model, "input": texts},
        timeout=300,
    )
    resp.raise_for_status()
    vectors = resp.json()["embeddings"]
    if any(len(v) != EMBED_DIM for v in vectors):
        raise ValueError(f"Expected {EMBED_DIM}-dim embeddings from {s.embed_model}")
    return vectors


def embed_one(text: str) -> list[float]:
    return embed([text])[0]


def model_available() -> bool:
    s = get_settings()
    try:
        tags = httpx.get(f"{s.ollama_url}/api/tags", timeout=10).json().get("models", [])
    except httpx.HTTPError:
        return False
    return any(m.get("name", "").split(":")[0] == s.embed_model for m in tags)


def pull_model() -> None:
    s = get_settings()
    with httpx.stream("POST", f"{s.ollama_url}/api/pull", json={"model": s.embed_model}, timeout=None) as r:
        r.raise_for_status()
        for _ in r.iter_lines():
            pass
