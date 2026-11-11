"""Run the agent: python -m opsagent "Compare on-time rates for north-loop and river-run"

Exit status: 0 with a valid handoff, 2 without one.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

from .policy import Session
from .tools import render_handoff


async def run(prompt: str, session: Session, model: str | None) -> int:
    from claude_agent_sdk import AssistantMessage, ClaudeSDKClient, TextBlock

    from .agent import build_options

    async with ClaudeSDKClient(options=build_options(session, model=model)) as client:
        await client.query(prompt)
        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        print(block.text)

    print()
    print(f"Permission callback consulted {session.permission_checks} time(s)")
    if session.denied:
        print(f"Denied tool calls: {', '.join(session.denied)}")
    for path in session.drafts:
        print(f"Draft (not sent): {path}")
    if session.handoff is None:
        print("NO HANDOFF: the agent stopped without one. Treat this run as failed.", file=sys.stderr)
        return 2
    print(render_handoff(session.handoff))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="opsagent")
    parser.add_argument("prompt")
    parser.add_argument("--workspace", default=".", help="directory the agent may read (default: current)")
    parser.add_argument("--outbox", default="outbox", help="where drafts are written")
    parser.add_argument("--model", default=None)
    args = parser.parse_args(argv)
    session = Session(root=os.path.abspath(args.workspace), outbox=os.path.abspath(args.outbox))
    return asyncio.run(run(args.prompt, session, args.model))


if __name__ == "__main__":
    sys.exit(main())
