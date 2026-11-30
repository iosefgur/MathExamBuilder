"""Gemini provider (google-genai) with JSON-schema output, retries, model fallback and the daily budget.

Quota handling (free tier): each model has its own daily quota. When a model's daily quota is exhausted,
it's skipped for the rest of the process and the next model in GEMINI_MODEL + GEMINI_FALLBACK_MODELS is used.
BudgetExceeded is raised only when every model is exhausted (or the local VISION_DAILY_LIMIT is reached).
"""

from __future__ import annotations

import logging
import re
import time

from pydantic import ValidationError

from mathexam.config import get_settings
from mathexam.llm.base import (BudgetExceeded, ImagePart, OutputTruncated, Part, ProviderError,
                               ProviderUnavailable, T, TextPart, quota_day, record_tokens, reserve_request)

log = logging.getLogger(__name__)
MIN_INTERVAL_SEC = 4.0  # pace requests to stay under free-tier per-minute limits
_last_call = 0.0
_exhausted: dict[str, object] = {}  # model -> quota day on which it was exhausted


def _pace() -> None:
    global _last_call
    wait = MIN_INTERVAL_SEC - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def _retry_delay(err: Exception, default: float) -> float:
    m = re.search(r"retry(?:Delay)?['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", str(err), re.I)
    return min(float(m.group(1)) + 1, 90) if m else default


def _is_daily_quota(err: Exception) -> bool:
    return bool(re.search(r"PerDay|per day|daily", str(err), re.I))


class GeminiProvider:
    name = "gemini"

    def __init__(self):
        from google import genai

        s = get_settings()
        key = s.gemini_api_key
        if not key:
            raise ProviderError("Gemini API key missing (secrets folder: gemini_api_key.txt)")
        self.client = genai.Client(api_key=key)
        self.models = [s.gemini_model, *[m for m in s.gemini_fallback_models if m != s.gemini_model]]
        self.daily_limit = s.vision_daily_limit

    def _available_models(self) -> list[str]:
        today = quota_day(self.name)
        return [m for m in self.models if _exhausted.get(m) != today]

    def _contents(self, parts: list[Part]):
        from google.genai import types

        out = []
        for p in parts:
            if isinstance(p, TextPart):
                out.append(types.Part.from_text(text=p.text))
            elif isinstance(p, ImagePart):
                out.append(types.Part.from_bytes(data=p.data, mime_type=p.mime))
        return out

    def generate(self, parts: list[Part], schema: type[T], system: str) -> tuple[T, dict]:
        from google.genai import errors, types

        contents = self._contents(parts)
        config = types.GenerateContentConfig(
            system_instruction=system, response_mime_type="application/json", response_schema=schema,
            temperature=0.1, max_output_tokens=32768,
        )
        models = self._available_models()
        if not models:
            raise BudgetExceeded(f"Gemini daily quota exhausted on all models ({', '.join(self.models)})")
        last_err: Exception | None = None
        why: dict[str, str] = {}  # model -> reason it gave up, for the final error message
        for model in models:
            for attempt in range(1, 4):
                reserve_request(self.name, model, self.daily_limit)
                _pace()
                try:
                    resp = self.client.models.generate_content(model=model, contents=contents, config=config)
                except errors.ClientError as e:
                    last_err = e
                    if e.code == 429:
                        if _is_daily_quota(e):
                            log.warning("%s: daily quota exhausted; switching model", model)
                            _exhausted[model] = quota_day(self.name)
                            why[model] = "daily quota exhausted"
                            break
                        delay = _retry_delay(e, 20 * attempt)
                        log.warning("%s 429 rate limit; retry in %.0fs", model, delay)
                        time.sleep(delay)
                        continue
                    if e.code == 404:
                        log.warning("%s unavailable (404); trying next model", model)
                        why[model] = "not available (404)"
                        break
                    raise ProviderError(f"Gemini {model} rejected the request: {e}") from e
                except errors.ServerError as e:
                    last_err = e
                    if attempt >= 2:
                        log.warning("%s server error twice (%s); trying next model", model, e.code)
                        why[model] = f"overloaded ({e.code})"
                        break
                    time.sleep(10 * attempt)
                    continue
                usage = getattr(resp, "usage_metadata", None)
                out_tokens = getattr(usage, "candidates_token_count", 0) or 0
                record_tokens(self.name, model, getattr(usage, "prompt_token_count", 0) or 0, out_tokens)
                finish = str(resp.candidates[0].finish_reason) if resp.candidates else ""
                if "MAX_TOKENS" in finish:
                    raise OutputTruncated(f"{model}: output hit the token limit ({out_tokens} tokens)")
                try:
                    parsed = resp.parsed if isinstance(resp.parsed, schema) else schema.model_validate_json(resp.text or "")
                except (ValidationError, ValueError) as e:
                    last_err = e
                    if "EOF while parsing" in str(e):  # truncated without a MAX_TOKENS flag
                        raise OutputTruncated(f"{model}: JSON cut off ({out_tokens} tokens)") from e
                    log.warning("%s returned invalid JSON (attempt %d): %s", model, attempt, str(e)[:200])
                    continue
                meta = {"provider": self.name, "model": model, "attempts": attempt,
                        "input_tokens": getattr(usage, "prompt_token_count", None), "output_tokens": out_tokens,
                        "finish_reason": finish}
                return parsed, meta
        if not self._available_models():
            raise BudgetExceeded(f"Gemini daily quota exhausted on all models ({', '.join(self.models)})")
        reasons = "; ".join(f"{m}: {r}" for m, r in why.items()) or str(last_err)[:200]
        if isinstance(last_err, errors.ServerError):
            raise ProviderUnavailable(f"no Gemini model available right now ({reasons})")
        raise ProviderError(f"all Gemini models failed ({reasons}): {str(last_err)[:300]}")
