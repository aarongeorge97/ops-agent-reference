"""Mutation check: inject one bug at a time into a copy and confirm the tests fail.

    python scripts/mutate.py        # exits 1 if any injected bug survives
"""
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P, T, A = "opsagent/policy.py", "opsagent/tools.py", "opsagent/agent.py"

MUTANTS = [
    ("allowlist ignored", P, "if name not in ALLOWED:", "if False:"),
    ("Grep back on the allowlist", P, 'READ_TOOLS = ("Read", "Glob")', 'READ_TOOLS = ("Read", "Glob", "Grep")'),
    ("workspace check skipped", P, "if not inside(root, path):", "if False:"),
    ("prefix match instead of path match", P, "target_real.startswith(root_real + os.sep)", "target_real.startswith(root_real)"),
    ("symlinks not resolved", P, "target_real = os.path.realpath(target)", "target_real = os.path.normpath(target)"),
    ("credential names not checked", P, "if SECRET_NAME.search(", "if False and SECRET_NAME.search("),
    ("credential check on the unresolved name", P, "SECRET_NAME.search(os.path.realpath(os.path.join(root, path)))", "SECRET_NAME.search(path)"),
    ("glob pattern escape allowed", P, 'if isinstance(value, str) and (".." in value', 'if False and (".." in value'),
    ("non-object input allowed", P, 'return Decision(False, "tool input is not an object")', "tool_input = {}"),
    ("verified without a number accepted", P, r'not re.search(r"\d", verified)', "False"),
    ("empty handoff field accepted", P, "if not isinstance(value, str) or not value.strip():", "if not isinstance(value, str):"),
    ("multi-line handoff field accepted", P, 'elif "\\n" in value.strip():', "elif False:"),
    ("handoff length limit off by one", P, "len(value.strip()) > 200", "len(value.strip()) > 201"),
    ("stop gate never blocks", P, "if session.nudges >= MAX_NUDGES:", "if True:"),
    ("stop gate never gives up", P, "if session.nudges >= MAX_NUDGES:", "if False:"),
    ("stop allowed without handoff", P, "if session.handoff is not None:\n        return Decision(True)", "if True:\n        return Decision(True)"),
    ("rate invented for an empty lane", T, "if stops == 0:", "if False:"),
    ("on-time rate inverted", T, "round(100 * on_time / stops, 1)", "round(100 * stops / on_time, 1)"),
    ("only the first week counted", T, 'sum(w["stops"] for w in weeks)', 'weeks[0]["stops"]'),
    ("draft not marked as unsent", T, "STATUS: DRAFT - NOT SENT", "STATUS: SENT"),
    ("draft file named from model text", T, 'name = f"draft-{len(session.drafts) + 1:03d}-{digest}.txt"\n    assert', 'name = subject + ".txt"\n    pass  # assert'),
    ("identical drafts overwrite", T, 'name = f"draft-{len(session.drafts) + 1:03d}-{digest}.txt"', 'name = f"draft-001-{digest}.txt"'),
    ("exclusive create dropped with overwrite", T, 'open(path, "x", encoding="utf-8")', 'open(os.path.join(session.outbox, "draft-001-000000000000.txt"), "w", encoding="utf-8")'),
    ("header injection allowed", T, 'if "\\n" in to or "\\n" in subject or "\\r" in to or "\\r" in subject:', "if False:"),
    ("body limit removed", T, "if len(body) > MAX_BODY:", "if False:"),
    ("rejected handoff recorded anyway", T, "    if problems:\n        return", "    session.handoff = args\n    if problems:\n        return"),
    ("tool errors not flagged", A, "    if is_error:\n", "    if False:\n"),
    ("hook fails open", A, "hooks=[make_pre_tool_hook(session)], on_failure=\"block\")", "hooks=[make_pre_tool_hook(session)], on_failure=\"continue\")"),
    ("hook only watches Bash", A, "HookMatcher(matcher=None, hooks=[make_pre_tool_hook", 'HookMatcher(matcher="Bash", hooks=[make_pre_tool_hook'),
    ("hook allows everything", A, "        if decision.allow:\n            return {}\n        session.denied", "        return {}\n        session.denied"),
    ("permission callback allows everything", A, "        if decision.allow:\n            return PermissionResultAllow()", "        if True:\n            return PermissionResultAllow()"),
    ("all built-in tools offered", A, "tools=list(READ_TOOLS),", "tools=None,"),
    ("allowed tools shadow the permission callback", A, "allowed_tools=[],", "allowed_tools=sorted(ALLOWED),"),
    ("user settings loaded", A, "setting_sources=[],", 'setting_sources=["user", "project"],'),
    ("machine MCP servers loaded", A, "strict_mcp_config=True,", "strict_mcp_config=False,"),
    ("permissions bypassed", A, 'permission_mode="default",', 'permission_mode="bypassPermissions",'),
    ("stop hook removed", A, '            "Stop": [HookMatcher(hooks=[make_stop_hook(session)])],\n', ""),
    ("stop hook never blocks", A, '        return {"decision": "block", "reason": decision.reason}', "        return {}"),
    ("tools share one global session", A, "return _result(T.submit_handoff(args, session))", "return _result(T.submit_handoff(args, Session(root='.', outbox='.')))"),
]


def tests_fail(directory):
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=directory,
                          capture_output=True, text=True, timeout=120)
    return proc.returncode != 0


def main():
    survivors = []
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "base")
        shutil.copytree(REPO, base, ignore=shutil.ignore_patterns(".git", "__pycache__", "outbox"))
        if tests_fail(base):
            sys.exit("the unmodified tests fail; fix that first")
        for label, path, old, new in MUTANTS:
            full = os.path.join(base, path)
            with open(full, encoding="utf-8") as handle:
                original = handle.read()
            if original.count(old) != 1:
                sys.exit(f"mutant '{label}' does not apply exactly once")
            with open(full, "w", encoding="utf-8") as handle:
                handle.write(original.replace(old, new))
            caught = tests_fail(base)
            with open(full, "w", encoding="utf-8") as handle:
                handle.write(original)
            print(("caught   " if caught else "SURVIVED ") + label)
            if not caught:
                survivors.append(label)
    print(f"\n{len(MUTANTS) - len(survivors)}/{len(MUTANTS)} injected bugs caught")
    sys.exit(1 if survivors else 0)


if __name__ == "__main__":
    main()
