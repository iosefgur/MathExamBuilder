"""Call an MCP tool of the hebrew-math-skills server directly (for development and checks).

Usage (inside the container):  python scripts/mcp_call.py <tool> '<json args>'
"""

import asyncio
import json
import sys

from mathexam.mcp_server import mcp


def main() -> None:
    tool = sys.argv[1]
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    result = asyncio.run(mcp.call_tool(tool, args))
    out = result[1] if isinstance(result, tuple) else result
    if isinstance(out, list) and out and hasattr(out[0], "text"):  # list of TextContent blocks
        texts = [c.text for c in out]
        try:
            out = [json.loads(t) for t in texts]
            out = out[0] if len(out) == 1 else out
        except json.JSONDecodeError:
            out = texts
    if isinstance(out, dict) and set(out) == {"result"}:
        out = out["result"]
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
