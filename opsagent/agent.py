"""Wires the policy and the tools into the Claude Agent SDK.

Three independent layers have to agree before a tool runs:

1. `tools` and one MCP server: the model is only offered the allowlist.
2. A PreToolUse hook, registered with `on_failure="block"`, so a hook that
   crashes blocks the call instead of waving it through.
3. `can_use_tool`, consulted for every call because `allowed_tools` is empty.

A Stop hook keeps the agent from finishing without a valid handoff.
"""
from __future__ import annotations

from typing import Any

from claude_agent_sdk import (
    ClaudeAgentOptions,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
    create_sdk_mcp_server,
    tool,
)

from . import tools as T
from .policy import ALLOWED, OPS_TOOLS, READ_TOOLS, SERVER, Session, check_tool, stop_decision

SYSTEM_PROMPT = """You are an operations analyst agent working on synthetic delivery-lane data.

Rules:
- You cannot send anything. `draft_message` saves a draft for a person to send.
- Report only numbers that came from `lane_stats`. If a lane has no data, say so.
- Finish every job by calling `submit_handoff`. `verified` must contain a number.
"""


def _result(pair: tuple[str, bool]) -> dict[str, Any]:
    text, is_error = pair
    out: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if is_error:
        out["is_error"] = True
    return out


def build_tools(session: Session) -> list:
    @tool("lane_stats", "On-time delivery statistics for one lane (synthetic data).", {"lane": str})
    async def lane_stats(args: dict) -> dict:
        return _result(T.lane_stats(args))

    @tool(
        "draft_message",
        "Save a message draft for a person to review and send. Never sends.",
        {"to": str, "subject": str, "body": str},
    )
    async def draft_message(args: dict) -> dict:
        return _result(T.draft_message(args, session))

    @tool(
        "submit_handoff",
        "End the job with a structured handoff. `verified` must contain a number.",
        {"outcome": str, "shipped": str, "verified": str, "did_not_do": str, "needs_human": str, "next": str},
    )
    async def submit_handoff(args: dict) -> dict:
        return _result(T.submit_handoff(args, session))

    return [lane_stats, draft_message, submit_handoff]


def make_pre_tool_hook(session: Session):
    async def pre_tool(input_data: Any, tool_use_id: str | None, context: Any) -> dict:
        name = input_data.get("tool_name", "")
        decision = check_tool(name, input_data.get("tool_input"), session.root)
        if decision.allow:
            return {}
        session.denied.append(name)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": decision.reason,
            }
        }

    return pre_tool


def make_can_use_tool(session: Session):
    async def can_use_tool(name: str, tool_input: dict, context: Any):
        session.permission_checks += 1
        decision = check_tool(name, tool_input, session.root)
        if decision.allow:
            return PermissionResultAllow()
        session.denied.append(name)
        return PermissionResultDeny(message=decision.reason)

    return can_use_tool


def make_stop_hook(session: Session):
    async def on_stop(input_data: Any, tool_use_id: str | None, context: Any) -> dict:
        decision = stop_decision(session)
        if decision.allow:
            return {}
        return {"decision": "block", "reason": decision.reason}

    return on_stop


def build_options(session: Session, model: str | None = None, max_turns: int = 12) -> ClaudeAgentOptions:
    server = create_sdk_mcp_server(name=SERVER, version="0.1.0", tools=build_tools(session))
    return ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        model=model,
        cwd=session.root,
        max_turns=max_turns,
        tools=list(READ_TOOLS),            # the only built-in tools on offer
        # Deliberately empty. A tool listed here is auto-approved BEFORE
        # can_use_tool is consulted, which would silently remove layer 3.
        allowed_tools=[],
        mcp_servers={SERVER: server},
        strict_mcp_config=True,            # no MCP servers from the machine's config
        setting_sources=[],                # no user or project settings, hooks or permissions
        permission_mode="default",
        can_use_tool=make_can_use_tool(session),
        hooks={
            "PreToolUse": [HookMatcher(matcher=None, hooks=[make_pre_tool_hook(session)], on_failure="block")],
            "Stop": [HookMatcher(hooks=[make_stop_hook(session)])],
        },
    )


__all__ = ["OPS_TOOLS", "SYSTEM_PROMPT", "build_options", "build_tools",
           "make_can_use_tool", "make_pre_tool_hook", "make_stop_hook"]
