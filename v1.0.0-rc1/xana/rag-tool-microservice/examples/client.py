# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Example client that calls the multimodal RAG tool over MCP.

Runs the full flow against a running server:

    1. list currently ingested documents
    2. ingest a PDF (by local path, or base64 with --base64)
    3. retrieve reranked multimodal hits for a query
    4. get a full grounded RAG answer

Usage:
    python examples/client.py --pdf /path/to/manual.pdf \
        --query "Wie wechsle ich die Plasmadüse?"

    # base64 upload instead of a server-visible path
    python examples/client.py --pdf ./manual.pdf --base64 \
        --query "Wo ist der Notaus-Schalter?"

Requires: pip install fastmcp
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
from pathlib import Path

from fastmcp import Client


def _print(title: str, payload) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


async def run(args: argparse.Namespace) -> None:
    async with Client(args.url, auth=args.token or None) as client:
        # 0) discover the exposed tools
        tools = await client.list_tools()
        _print("available tools", [t.name for t in tools])

        # 1) list existing manuals
        listed = await client.call_tool("list_manuals", {})
        _print("list_manuals", listed.data)

        # 2) ingest
        if args.pdf:
            pdf_path = Path(args.pdf)
            if args.base64:
                b64 = base64.b64encode(pdf_path.read_bytes()).decode("utf-8")
                result = await client.call_tool(
                    "ingest_manual_base64",
                    {"filename": pdf_path.name, "pdf_base64": b64},
                )
            else:
                result = await client.call_tool(
                    "ingest_manual_path", {"pdf_path": str(pdf_path)}
                )
            _print("ingest", result.data)

        # 3) search evidence passages
        retrieved = await client.call_tool(
            "search_doc", {"query": args.query, "top_n": args.top_n}
        )
        _print("search_doc", retrieved.data)

        # 4) grounded answer
        answered = await client.call_tool(
            "answer_from_manuals", {"query": args.query, "top_n": args.top_n}
        )
        _print("answer_from_manuals", answered.data)


def main() -> None:
    parser = argparse.ArgumentParser(description="Multimodal RAG tool MCP client")
    parser.add_argument(
        "--url",
        default="http://localhost:9800/mcp",
        help="MCP endpoint URL (default: http://localhost:9800/mcp)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("RAG_MCP_TOKEN"),
        help="MCP_API_KEY of the gateway, sent as a bearer token "
        "(default: $RAG_MCP_TOKEN)",
    )
    parser.add_argument("--pdf", help="Path to a PDF to ingest (optional)")
    parser.add_argument(
        "--base64",
        action="store_true",
        help="Upload the PDF as base64 instead of a server-visible path",
    )
    parser.add_argument(
        "--query",
        default="Wie wechsle ich die Plasmadüse am Plasmaschneider?",
        help="Query for retrieve / answer",
    )
    parser.add_argument("--top-n", type=int, default=5, dest="top_n")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
