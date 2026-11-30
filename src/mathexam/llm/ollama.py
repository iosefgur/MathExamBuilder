"""Local provider via Ollama (/api/chat with a JSON-schema `format`). No quota; speed depends on the CPU.

Settings (env): OLLAMA_URL, OLLAMA_LLM_MODEL (default qwen3:8b), OLLAMA_NUM_CTX (default 16384).
Images are passed only if the model supports vision (e.g. qwen2.5vl, gemma3); otherwise they're dropped
and the result notes say so.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time

import httpx
from pydantic import ValidationError

from mathexam.config import get_settings
from mathexam.llm.base import ImagePart, OutputTruncated, Part, ProviderError, T, TextPart

log = logging.getLogger(__name__)
VISION_FAMILIES = ("vl", "gemma3", "llava", "minicpm-v", "llama3.2-vision", "mistral-small3")


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str | None = None, num_ctx: int | None = None, num_predict: int = 12000):
        self.url = get_settings().ollama_url
        self.model = model or os.environ.get("OLLAMA_LLM_MODEL", "qwen3:8b")
        self.num_ctx = num_ctx or int(os.environ.get("OLLAMA_NUM_CTX", "16384"))
        self.num_predict = num_predict
        self.vision = any(v in self.model for v in VISION_FAMILIES)

    def generate(self, parts: list[Part], schema: type[T], system: str) -> tuple[T, dict]:
        texts, images, dropped = [], [], 0
        for p in parts:
            if isinstance(p, TextPart):
                texts.append(p.text)
            elif isinstance(p, ImagePart):
                if self.vision:
                    images.append(base64.b64encode(p.data).decode())
                else:
                    dropped += 1
        user = {"role": "user", "content": "\n\n".join(texts)}
        if images:
            user["images"] = images
        body = {
            "model": self.model, "stream": False, "think": False,
            "messages": [{"role": "system", "content": system}, user],
            "format": schema.model_json_schema(),
            "options": {"temperature": 0.1, "num_ctx": self.num_ctx, "num_predict": self.num_predict},
            "keep_alive": "30m",
        }
        t0 = time.monotonic()
        try:
            r = httpx.post(f"{self.url}/api/chat", json=body, timeout=httpx.Timeout(7200, connect=30))
        except httpx.HTTPError as e:
            raise ProviderError(f"Ollama request failed: {e}") from e
        if r.status_code != 200:
            raise ProviderError(f"Ollama {self.model}: HTTP {r.status_code} {r.text[:300]}")
        data = r.json()
        elapsed = time.monotonic() - t0
        meta = {
            "provider": self.name, "model": self.model, "attempts": 1, "elapsed_sec": round(elapsed, 1),
            "input_tokens": data.get("prompt_eval_count"), "output_tokens": data.get("eval_count"),
            "prompt_tok_per_sec": _rate(data.get("prompt_eval_count"), data.get("prompt_eval_duration")),
            "gen_tok_per_sec": _rate(data.get("eval_count"), data.get("eval_duration")),
            "finish_reason": data.get("done_reason"), "images_dropped": dropped,
        }
        if data.get("done_reason") == "length":
            raise OutputTruncated(f"{self.model}: output hit num_predict={self.num_predict}")
        content = data.get("message", {}).get("content", "")
        try:
            return schema.model_validate_json(content), meta
        except (ValidationError, ValueError) as e:
            raise ProviderError(f"{self.model} returned invalid JSON: {str(e)[:200]} | {json.dumps(content[:200])}") from e


def _rate(count, duration_ns) -> float | None:
    return round(count / (duration_ns / 1e9), 2) if count and duration_ns else None
