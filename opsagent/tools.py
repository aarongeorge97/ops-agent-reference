"""The agent's three tools as plain functions. No SDK imports.

Each returns (text, is_error). `agent.py` wraps them for the SDK.
"""
from __future__ import annotations

import hashlib
import json
import os
import re

from .policy import HANDOFF_FIELDS, Session, handoff_problems

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "lanes.json")
MAX_BODY = 4000


def load_lanes(path: str = DATA) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def lane_stats(args: dict, lanes: dict | None = None) -> tuple[str, bool]:
    lanes = load_lanes() if lanes is None else lanes
    lane = args.get("lane") if isinstance(args, dict) else None
    if not isinstance(lane, str) or lane not in lanes:
        return "Unknown lane. Known lanes: " + ", ".join(sorted(lanes)), True
    weeks = lanes[lane]["weeks"]
    stops = sum(w["stops"] for w in weeks)
    on_time = sum(w["on_time"] for w in weeks)
    if stops == 0:
        # Never invent a rate from no data.
        return json.dumps({"lane": lane, "weeks": len(weeks), "stops": 0, "on_time_pct": None}), False
    return json.dumps({
        "lane": lane,
        "weeks": len(weeks),
        "stops": stops,
        "on_time": on_time,
        "on_time_pct": round(100 * on_time / stops, 1),
    }), False


def draft_message(args: dict, session: Session) -> tuple[str, bool]:
    """Write a draft into the outbox. There is no send path in this program."""
    if not isinstance(args, dict):
        return "arguments must be an object", True
    to, subject, body = args.get("to"), args.get("subject"), args.get("body")
    for label, value in (("to", to), ("subject", subject), ("body", body)):
        if not isinstance(value, str) or not value.strip():
            return f"{label} is required", True
    if len(body) > MAX_BODY:
        return f"body is over {MAX_BODY} characters; drafts stay minimal", True
    if "\n" in to or "\n" in subject or "\r" in to or "\r" in subject:
        return "to and subject must be single lines", True
    # The file name is derived from a hash, never from model-supplied text.
    digest = hashlib.sha256("\x1f".join((to, subject, body)).encode()).hexdigest()[:12]
    name = f"draft-{len(session.drafts) + 1:03d}-{digest}.txt"
    assert re.fullmatch(r"[a-z0-9.\-]+", name)
    os.makedirs(session.outbox, exist_ok=True)
    path = os.path.join(session.outbox, name)
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(f"STATUS: DRAFT - NOT SENT\nTo: {to}\nSubject: {subject}\n\n{body}\n")
    session.drafts.append(path)
    return f"Draft saved as {name}. It has not been sent; a person sends it.", False


def submit_handoff(args: dict, session: Session) -> tuple[str, bool]:
    problems = handoff_problems(args)
    if problems:
        return "Handoff rejected: " + "; ".join(problems), True
    session.handoff = {name: args[name].strip() for name in HANDOFF_FIELDS}
    return "Handoff accepted. You may stop.", False


def render_handoff(handoff: dict) -> str:
    labels = {
        "outcome": "Outcome", "shipped": "Shipped", "verified": "Verified",
        "did_not_do": "Did NOT do", "needs_human": "Needs human", "next": "Next",
    }
    return "\n".join(["HANDOFF"] + [f"{labels[k] + ':':<13} {handoff[k]}" for k in HANDOFF_FIELDS])
