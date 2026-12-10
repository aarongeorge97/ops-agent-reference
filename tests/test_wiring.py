"""Checks the SDK wiring by calling the real callbacks and reading the real options.

Needs `claude-agent-sdk` installed. Does not start the CLI or call a model.
"""
import asyncio
import os
import subprocess
import sys
import tempfile
import unittest

try:
    import claude_agent_sdk as sdk

    from opsagent import agent as A
except ImportError:  # pragma: no cover
    sdk = None

from opsagent.policy import ALLOWED, MAX_NUDGES, OPS_TOOLS, Session

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOOD = {"outcome": "o", "shipped": "s", "verified": "2 lanes checked", "did_not_do": "d",
        "needs_human": "n", "next": "x"}


def run(coro):
    return asyncio.run(coro)


@unittest.skipIf(sdk is None, "claude-agent-sdk is not installed")
class TestWiring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = os.path.realpath(self.tmp.name)
        self.session = Session(root=root, outbox=os.path.join(root, "outbox"))
        self.options = A.build_options(self.session)

    def pre(self, name, tool_input):
        (matcher,) = self.options.hooks["PreToolUse"]
        (hook,) = matcher.hooks
        return run(hook({"hook_event_name": "PreToolUse", "tool_name": name, "tool_input": tool_input}, "t1", None))

    # -- layer 1: what the model is offered
    def test_only_read_only_builtins_are_offered(self):
        self.assertEqual(self.options.tools, ["Read", "Glob"])
        # Anything in allowed_tools is approved before can_use_tool runs.
        self.assertEqual(self.options.allowed_tools, [])

    def test_no_outside_configuration_is_loaded(self):
        self.assertEqual(self.options.setting_sources, [])
        self.assertTrue(self.options.strict_mcp_config)
        self.assertEqual(list(self.options.mcp_servers), ["ops"])
        self.assertEqual(self.options.permission_mode, "default")
        self.assertEqual(self.options.cwd, self.session.root)

    def test_every_allowlisted_ops_tool_exists(self):
        names = sorted(t.name for t in A.build_tools(self.session))
        self.assertEqual(names, sorted(OPS_TOOLS))
        for name in names:
            self.assertIn(f"mcp__ops__{name}", ALLOWED)

    def test_no_tool_is_named_send(self):
        for t in A.build_tools(self.session):
            self.assertNotIn("send", t.name)

    # -- layer 2: the hook
    def test_hook_fails_closed_and_matches_everything(self):
        (matcher,) = self.options.hooks["PreToolUse"]
        self.assertEqual(matcher.on_failure, "block")
        self.assertIsNone(matcher.matcher)

    def test_hook_denies_with_the_documented_shape(self):
        out = self.pre("Bash", {"command": "echo hi"})
        specific = out["hookSpecificOutput"]
        self.assertEqual(specific["hookEventName"], "PreToolUse")
        self.assertEqual(specific["permissionDecision"], "deny")
        self.assertIn("allowlist", specific["permissionDecisionReason"])
        self.assertEqual(self.session.denied, ["Bash"])

    def test_hook_has_no_opinion_on_allowed_calls(self):
        self.assertEqual(self.pre("mcp__ops__lane_stats", {"lane": "north-loop"}), {})
        self.assertEqual(self.pre("Read", {"file_path": "notes.md"}), {})
        self.assertEqual(self.session.denied, [])

    def test_hook_denies_reads_outside_workspace(self):
        out = self.pre("Read", {"file_path": "/etc/passwd"})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_hook_denies_malformed_input_instead_of_raising(self):
        (hook,) = self.options.hooks["PreToolUse"][0].hooks
        for payload in ({}, {"tool_name": "Read"}, {"tool_name": "Read", "tool_input": None}):
            out = run(hook(payload, None, None))
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", payload)

    # -- layer 3: the permission callback
    def test_can_use_tool_agrees_with_the_hook(self):
        cb = self.options.can_use_tool
        self.assertIsInstance(run(cb("mcp__ops__draft_message", {}, None)), sdk.PermissionResultAllow)
        denied = run(cb("Write", {"file_path": "x"}, None))
        self.assertIsInstance(denied, sdk.PermissionResultDeny)
        self.assertTrue(denied.message)
        self.assertIsInstance(run(cb("Read", {"file_path": ".env"}, None)), sdk.PermissionResultDeny)
        self.assertEqual(self.session.permission_checks, 3)

    def test_sdk_does_not_warn_that_the_callback_is_shadowed(self):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            A.build_options(self.session)

    # -- the tools, through the SDK wrapper
    def tool(self, name):
        return next(t for t in A.build_tools(self.session) if t.name == name)

    def test_tool_results_use_the_sdk_shape(self):
        ok = run(self.tool("lane_stats").handler({"lane": "river-run"}))
        self.assertEqual(ok["content"][0]["type"], "text")
        self.assertNotIn("is_error", ok)
        bad = run(self.tool("lane_stats").handler({"lane": "nope"}))
        self.assertIs(bad["is_error"], True)

    def test_draft_tool_writes_to_this_sessions_outbox(self):
        out = run(self.tool("draft_message").handler({"to": "a", "subject": "b", "body": "c"}))
        self.assertNotIn("is_error", out)
        self.assertEqual(len(os.listdir(self.session.outbox)), 1)

    # -- the stop gate
    def stop(self):
        (matcher,) = self.options.hooks["Stop"]
        return run(matcher.hooks[0]({"hook_event_name": "Stop", "stop_hook_active": False}, None, None))

    def test_stop_is_blocked_until_handoff(self):
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertIn("submit_handoff", out["reason"])
        run(self.tool("submit_handoff").handler(dict(GOOD)))
        self.assertEqual(self.stop(), {})

    def test_stop_gate_cannot_loop_forever(self):
        outs = [self.stop() for _ in range(MAX_NUDGES + 3)]
        self.assertEqual([o.get("decision") for o in outs], ["block"] * MAX_NUDGES + [None] * 3)
        self.assertIsNone(self.session.handoff)

    def test_sessions_do_not_share_state(self):
        other = Session(root=self.session.root, outbox=os.path.join(self.session.root, "other"))
        A.build_options(other)
        run(self.tool("submit_handoff").handler(dict(GOOD)))
        self.assertIsNone(other.handoff)

    def test_system_prompt_states_the_rules(self):
        for phrase in ("cannot send", "submit_handoff", "lane_stats"):
            self.assertIn(phrase, self.options.system_prompt)


class TestCli(unittest.TestCase):
    def test_help_runs_from_another_directory(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            env = dict(os.environ, PYTHONPATH=REPO)
            proc = subprocess.run([sys.executable, "-m", "opsagent", "--help"], cwd=elsewhere, env=env,
                                  capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--workspace", proc.stdout)

    def test_policy_imports_without_the_sdk(self):
        code = ("import sys; sys.modules['claude_agent_sdk'] = None\n"
                "import opsagent.policy, opsagent.tools\n"
                "print(opsagent.tools.lane_stats({'lane': 'river-run'})[1])")
        proc = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.stdout.strip(), "False", proc.stderr)


if __name__ == "__main__":
    unittest.main()
