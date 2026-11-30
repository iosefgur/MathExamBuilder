"""Check the Gemini API key without revealing it: shape, accessible models, one tiny request.

Run inside the container:
    python scripts/check_gemini.py [--model NAME] [--compare-sha SHA256_HEX]
--compare-sha prints only whether the saved key's sha256 matches the given hash (for example, to check
whether it's a key that was exposed somewhere).
"""

import argparse
import hashlib
import re
import sys

from mathexam.config import get_settings


def redact(text: str, key: str) -> str:
    return text.replace(key, "***") if key else text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--compare-sha")
    args = ap.parse_args()
    s = get_settings()
    key = s.gemini_api_key or ""
    if not key:
        print("NO KEY: the secrets folder has no gemini_api_key.txt (or it's empty)")
        return 1
    if args.compare_sha:
        print("saved key matches the given hash:", hashlib.sha256(key.encode()).hexdigest() == args.compare_sha.lower())
        return 0
    configured = args.model or s.gemini_model
    shape = ("AIza... (standard API key)" if key.startswith("AIza")
             else "AQ.... (newer AI Studio key format)" if key.startswith("AQ.")
             else "unrecognized prefix")
    problems = []
    if key != key.strip() or re.search(r"\s", key):
        problems.append("contains whitespace or line breaks")
    if key[:1] in "\"'" or key[-1:] in "\"'":
        problems.append("is wrapped in quotes")
    print(f"key shape: {shape}, length {len(key)}" + (f" | PROBLEM: {', '.join(problems)}" if problems else ""))

    from google import genai
    client = genai.Client(api_key=key)
    try:
        names = sorted(m.name.removeprefix("models/") for m in client.models.list())
    except Exception as e:  # noqa: BLE001
        print("LIST MODELS FAILED:", redact(f"{type(e).__name__}: {e}", key)[:600])
        return 1
    flash = [n for n in names if "flash" in n and "embedding" not in n]
    print(f"models available: {len(names)}; flash models: {', '.join(flash[:12])}")
    print(f"configured model: {configured} -> {'available' if configured in names else 'NOT FOUND'}")

    model = configured if configured in names else (flash[0] if flash else None)
    if not model:
        return 1
    try:
        r = client.models.generate_content(model=model, contents="ענה במילה אחת בלבד: כמה זה 2+3?")
        print(f"test request on {model}: OK -> {(r.text or '').strip()[:40]!r}")
    except Exception as e:  # noqa: BLE001
        print(f"test request on {model} FAILED:", redact(f"{type(e).__name__}: {e}", key)[:600])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
