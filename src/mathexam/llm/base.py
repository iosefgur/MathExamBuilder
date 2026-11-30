"""Provider-neutral message parts, errors, and the daily request budget."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, TypeVar
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from mathexam.db import connect

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class ImagePart:
    data: bytes
    mime: str = "image/png"


Part = TextPart | ImagePart


class ProviderError(RuntimeError):
    pass


class BudgetExceeded(ProviderError):
    """The daily request budget is used up. Work stops and resumes on a later run."""


class ProviderUnavailable(ProviderError):
    """Every model is temporarily overloaded (5xx). The file isn't at fault: put it back in the queue."""


class OutputTruncated(ProviderError):
    """The answer hit the output-token limit. Retrying the same input won't help: split the input instead."""


class Provider(Protocol):
    name: str

    def generate(self, parts: list[Part], schema: type[T], system: str) -> tuple[T, dict]:
        """Return (parsed result, meta), where meta has model, attempts and tokens."""
        ...


# ------------------------------------------------------------------ budget
QUOTA_TZ = {"gemini": ZoneInfo("America/Los_Angeles")}  # Gemini free-tier quotas reset at Pacific midnight


def quota_day(provider: str):
    return datetime.now(QUOTA_TZ.get(provider, ZoneInfo("UTC"))).date()


def requests_today(provider: str) -> int:
    with connect() as conn:
        row = conn.execute("SELECT coalesce(sum(requests), 0) AS n FROM llm_usage WHERE day = %s AND provider = %s",
                           (quota_day(provider), provider)).fetchone()
    return int(row["n"])


def reserve_request(provider: str, model: str, daily_limit: int) -> None:
    """Count one request against today's budget, or raise BudgetExceeded. Every attempt counts, retries included."""
    day = quota_day(provider)
    with connect() as conn:
        used = conn.execute("SELECT coalesce(sum(requests), 0) AS n FROM llm_usage WHERE day = %s AND provider = %s",
                            (day, provider)).fetchone()["n"]
        if used >= daily_limit:
            raise BudgetExceeded(f"{provider}: daily request budget used up ({used}/{daily_limit}, day {day})")
        conn.execute(
            "INSERT INTO llm_usage (day, provider, model, requests) VALUES (%s, %s, %s, 1)"
            " ON CONFLICT (day, provider, model) DO UPDATE SET requests = llm_usage.requests + 1",
            (day, provider, model))
        conn.commit()


def record_tokens(provider: str, model: str, input_tokens: int, output_tokens: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE llm_usage SET input_tokens = input_tokens + %s, output_tokens = output_tokens + %s"
            " WHERE day = %s AND provider = %s AND model = %s",
            (input_tokens or 0, output_tokens or 0, quota_day(provider), provider, model))
        conn.commit()
