"""Policy for the reference agent. Pure functions, no SDK imports.

Everything here can be tested without a model, a network or the SDK.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

SERVER = "ops"
OPS_TOOLS = ("lane_stats", "draft_message", "submit_handoff")
# Grep is deliberately absent: searching a directory reads every file in it,
# including the credential files that Read refuses by name.
READ_TOOLS = ("Read", "Glob")
ALLOWED = frozenset(READ_TOOLS) | frozenset(f"mcp__{SERVER}__{t}" for t in OPS_TOOLS)

# File names an agent has no business reading, wherever they are.
SECRET_NAME = re.compile(
    r"(^|/)(\.env(\..*)?|\.netrc|\.npmrc|id_(rsa|ed25519|ecdsa)(\.pub)?|credentials(\.json)?|.*\.pem|.*\.key)$",
    re.IGNORECASE,
)

HANDOFF_FIELDS = ("outcome", "shipped", "verified", "did_not_do", "needs_human", "next")
MAX_NUDGES = 2


@dataclass(frozen=True)
class Decision:
    allow: bool
    reason: str = ""


def inside(root: str, path: str) -> bool:
    """True when `path` resolves to `root` or something under it (symlinks followed)."""
    root_real = os.path.realpath(root)
    target = path if os.path.isabs(path) else os.path.join(root_real, path)
    target_real = os.path.realpath(target)
    return target_real == root_real or target_real.startswith(root_real + os.sep)


def check_tool(name: str, tool_input: object, root: str) -> Decision:
    """Decide one tool call. Anything not explicitly allowed is denied."""
    if name not in ALLOWED:
        return Decision(False, f"{name} is not on this agent's allowlist")
    if not isinstance(tool_input, dict):
        return Decision(False, "tool input is not an object")
    if name in READ_TOOLS:
        key = "file_path" if name == "Read" else "path"
        path = tool_input.get(key)
        if path is None and name != "Read":
            path = root  # Glob defaults to the working directory
        if not isinstance(path, str) or not path:
            return Decision(False, f"{name} needs a path")
        if not inside(root, path):
            return Decision(False, "path is outside the workspace")
        if SECRET_NAME.search(os.path.realpath(os.path.join(root, path))):
            return Decision(False, "that file name looks like a credential")
        for extra in ("pattern", "glob"):
            value = tool_input.get(extra)
            if isinstance(value, str) and (".." in value or value.startswith(("/", "~"))):
                return Decision(False, "pattern reaches outside the workspace")
    return Decision(True)


def handoff_problems(fields: object) -> list[str]:
    """Why a handoff is not acceptable. Empty list means it is."""
    if not isinstance(fields, dict):
        return ["handoff must be an object"]
    problems = []
    for name in HANDOFF_FIELDS:
        value = fields.get(name)
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{name} is missing or empty")
        elif "\n" in value.strip():
            problems.append(f"{name} must be a single line")
        elif len(value.strip()) > 200:
            problems.append(f"{name} is over 200 characters")
    verified = fields.get("verified")
    if isinstance(verified, str) and verified.strip() and not re.search(r"\d", verified):
        problems.append("verified must contain the number that proves it")
    return problems


@dataclass
class Session:
    """State for one run. The hooks and tools close over this."""

    root: str
    outbox: str
    handoff: dict | None = None
    nudges: int = 0
    permission_checks: int = 0
    denied: list[str] = field(default_factory=list)
    drafts: list[str] = field(default_factory=list)


def stop_decision(session: Session) -> Decision:
    """May the agent stop? Not until it has handed off, up to MAX_NUDGES reminders.

    After that it is allowed to stop and the run is reported as failed. An
    agent that will not hand off should end loudly, not loop forever.
    """
    if session.handoff is not None:
        return Decision(True)
    if session.nudges >= MAX_NUDGES:
        return Decision(True, "gave up waiting for a handoff")
    session.nudges += 1
    return Decision(False, "You have not called submit_handoff. Call it now, with a number in `verified`.")
