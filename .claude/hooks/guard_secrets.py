"""PreToolUse guard: block Claude tools from reading secret files.

Exit code 2 blocks the tool call, and the stderr message is shown to Claude.
Listing file names (Get-ChildItem / ls / dir / Test-Path) is allowed; reading contents isn't.
This is a guardrail against accidental leaks into the conversation, not a security boundary.
"""

import json
import re
import sys

SECRET = re.compile(
    r"(\.secrets([\\/]|$|\b)|nas_docs_viewer|service_account[^\\/\s\"']*\.json"
    r"|gen-lang-client-[^\\/\s\"']*\.json|gemini_api_key)",
    re.IGNORECASE,
)
LISTING_ONLY = re.compile(r"^\s*(Get-ChildItem|gci|ls|dir|Test-Path)\b", re.IGNORECASE)


def main() -> int:
    raw = sys.stdin.read()
    try:
        event = json.loads(raw)
    except json.JSONDecodeError:  # fail closed: unparseable input that mentions a secret is blocked
        return block("unparseable hook input referencing a secret") if SECRET.search(raw) else 0
    tool = event.get("tool_name", "")
    inp = event.get("tool_input", {}) or {}

    if tool in ("Bash", "PowerShell"):
        cmd = inp.get("command", "")
        if SECRET.search(cmd) and not LISTING_ONLY.match(cmd):
            return block(f"{tool} command references a secret file")
    else:  # Read, Edit, Grep
        target = " ".join(str(inp.get(k, "")) for k in ("file_path", "path", "glob"))
        if SECRET.search(target):
            return block(f"{tool} targets a secret file")
    return 0


def block(reason: str) -> int:
    print(
        f"Blocked by .claude/hooks/guard_secrets.py: {reason}. Secrets in .secrets/ must not be read into "
        "the conversation. The application reads them at runtime (scripts/dc.ps1, mathexam.config).",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
