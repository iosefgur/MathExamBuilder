"""LLM providers behind one interface (Gemini by default; swappable via VISION_PROVIDER)."""

from __future__ import annotations

from mathexam.llm.base import (BudgetExceeded, ImagePart, OutputTruncated, Provider, ProviderError,
                               ProviderUnavailable, TextPart)


def get_provider() -> Provider:
    from mathexam.config import get_settings

    name = get_settings().vision_provider.lower()
    if name == "gemini":
        from mathexam.llm.gemini import GeminiProvider
        return GeminiProvider()
    if name == "ollama":
        from mathexam.llm.ollama import OllamaProvider
        return OllamaProvider()
    raise ProviderError(f"VISION_PROVIDER={name!r} isn't implemented (available: gemini, ollama)")


__all__ = ["BudgetExceeded", "ImagePart", "OutputTruncated", "Provider", "ProviderError", "ProviderUnavailable",
           "TextPart", "get_provider"]
