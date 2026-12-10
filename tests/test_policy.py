"""Policy and tool tests. No SDK, no model, no network."""
import json
import os
import pathlib
import tempfile
import unittest

from opsagent import tools as T
from opsagent.policy import MAX_NUDGES, Session, check_tool, handoff_problems, inside, stop_decision

GOOD = {
    "outcome": "Compare two lanes", "shipped": "one draft in the outbox",
    "verified": "lane_stats returned 379 stops for north-loop", "did_not_do": "sent nothing",
    "needs_human": "review and send the draft", "next": "look at river-run week 2",
}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(os.path.join(self.tmp.name, "ws"))
        os.makedirs(os.path.join(self.root, "sub"))
        self.session = Session(root=self.root, outbox=os.path.join(self.tmp.name, "outbox"))


class TestAllowlist(Base):
    def test_unlisted_tools_are_denied(self):
        for name in ("Bash", "Write", "Edit", "WebFetch", "Grep", "Agent", "mcp__ops__send_message",
                     "mcp__other__lane_stats", "", "read"):
            self.assertFalse(check_tool(name, {}, self.root).allow, name)

    def test_ops_tools_are_allowed(self):
        for name in ("mcp__ops__lane_stats", "mcp__ops__draft_message", "mcp__ops__submit_handoff"):
            self.assertTrue(check_tool(name, {}, self.root).allow, name)

    def test_non_object_input_is_denied(self):
        for bad in (None, "x", ["a"], 3):
            self.assertFalse(check_tool("mcp__ops__lane_stats", bad, self.root).allow)


class TestReadPaths(Base):
    def test_inside_workspace_allowed(self):
        self.assertTrue(check_tool("Read", {"file_path": "sub/notes.md"}, self.root).allow)
        self.assertTrue(check_tool("Read", {"file_path": os.path.join(self.root, "a.txt")}, self.root).allow)
        self.assertTrue(check_tool("Glob", {"pattern": "**/*.md"}, self.root).allow)

    def test_outside_workspace_denied(self):
        for path in ("/etc/passwd", "../secret.txt", "sub/../../x", self.root + "-sibling/a.txt"):
            self.assertFalse(check_tool("Read", {"file_path": path}, self.root).allow, path)
        self.assertFalse(check_tool("Glob", {"pattern": "*", "path": "/"}, self.root).allow)

    def test_sibling_directory_with_same_prefix_is_outside(self):
        self.assertFalse(inside(self.root, self.root + "x"))
        self.assertTrue(inside(self.root, self.root))

    def test_symlink_out_of_workspace_denied(self):
        outside = os.path.join(self.tmp.name, "outside.txt")
        open(outside, "w").close()
        os.symlink(outside, os.path.join(self.root, "link.txt"))
        self.assertFalse(check_tool("Read", {"file_path": "link.txt"}, self.root).allow)

    def test_credential_file_names_denied(self):
        for name in (".env", ".env.local", "sub/.ENV", "id_rsa", "sub/id_ed25519", "server.pem",
                     "tls.key", "credentials.json", ".netrc"):
            self.assertFalse(check_tool("Read", {"file_path": name}, self.root).allow, name)

    def test_symlink_to_credential_file_denied(self):
        open(os.path.join(self.root, ".env"), "w").close()
        os.symlink(os.path.join(self.root, ".env"), os.path.join(self.root, "harmless.txt"))
        self.assertFalse(check_tool("Read", {"file_path": "harmless.txt"}, self.root).allow)

    def test_ordinary_names_containing_env_allowed(self):
        for name in ("environment.md", "keynote.txt", "sub/env.md"):
            self.assertTrue(check_tool("Read", {"file_path": name}, self.root).allow, name)

    def test_read_needs_a_path(self):
        for bad in ({}, {"file_path": ""}, {"file_path": 3}):
            self.assertFalse(check_tool("Read", bad, self.root).allow)

    def test_glob_pattern_cannot_escape(self):
        for pattern in ("../*", "/etc/*", "~/x", "sub/../../*"):
            self.assertFalse(check_tool("Glob", {"pattern": pattern}, self.root).allow, pattern)


class TestLaneStats(unittest.TestCase):
    def test_rate_is_computed_from_the_data(self):
        text, err = T.lane_stats({"lane": "north-loop"})
        self.assertFalse(err)
        out = json.loads(text)
        self.assertEqual((out["stops"], out["on_time"], out["weeks"]), (379, 352, 3))
        self.assertEqual(out["on_time_pct"], 92.9)

    def test_second_lane_differs(self):
        out = json.loads(T.lane_stats({"lane": "river-run"})[0])
        self.assertEqual((out["stops"], out["on_time_pct"]), (200, 91.0))

    def test_empty_lane_reports_no_rate(self):
        out = json.loads(T.lane_stats({"lane": "new-lane"})[0])
        self.assertIsNone(out["on_time_pct"])
        self.assertEqual(out["stops"], 0)

    def test_unknown_lane_is_an_error(self):
        for bad in ({"lane": "nope"}, {}, {"lane": 3}, None):
            self.assertTrue(T.lane_stats(bad)[1])


class TestDraft(Base):
    def draft(self, **over):
        args = {"to": "Lane manager", "subject": "On-time summary", "body": "North loop ran at 92.9%."}
        args.update(over)
        return T.draft_message(args, self.session)

    def test_draft_lands_in_outbox_marked_not_sent(self):
        text, err = self.draft()
        self.assertFalse(err)
        self.assertIn("not been sent", text)
        (path,) = self.session.drafts
        self.assertEqual(os.path.dirname(path), self.session.outbox)
        content = pathlib.Path(path).read_text()
        self.assertTrue(content.startswith("STATUS: DRAFT - NOT SENT\n"))
        self.assertIn("North loop ran at 92.9%.", content)

    def test_file_name_never_comes_from_the_model(self):
        self.draft(to="../../etc/passwd", subject="../x")
        (path,) = self.session.drafts
        self.assertRegex(os.path.basename(path), r"^draft-001-[0-9a-f]{12}\.txt$")
        self.assertEqual(os.listdir(self.session.outbox), [os.path.basename(path)])
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["outbox", "ws"])

    def test_two_identical_drafts_do_not_overwrite(self):
        self.draft()
        self.draft()
        self.assertEqual(len(set(self.session.drafts)), 2)
        self.assertEqual(len(os.listdir(self.session.outbox)), 2)

    def test_missing_fields_rejected_and_nothing_written(self):
        for over in ({"to": ""}, {"subject": "  "}, {"body": None}):
            self.assertTrue(self.draft(**over)[1])
        self.assertFalse(os.path.exists(self.session.outbox))

    def test_header_injection_rejected(self):
        self.assertTrue(self.draft(subject="Hi\nSTATUS: SENT")[1])
        self.assertTrue(self.draft(to="a\rb")[1])

    def test_long_body_rejected(self):
        self.assertFalse(self.draft(body="x" * T.MAX_BODY)[1])
        self.assertTrue(self.draft(body="x" * (T.MAX_BODY + 1))[1])

    def test_module_has_no_way_to_send(self):
        import opsagent.policy
        import opsagent.tools
        for module in (opsagent.tools, opsagent.policy):
            source = pathlib.Path(module.__file__).read_text()
            for word in ("smtplib", "urllib", "http.client", "requests", "socket", "subprocess", "os.system"):
                self.assertNotIn(word, source, f"{word} in {module.__name__}")


class TestHandoff(Base):
    def test_good_handoff_accepted(self):
        self.assertEqual(handoff_problems(GOOD), [])
        text, err = T.submit_handoff(dict(GOOD), self.session)
        self.assertFalse(err)
        self.assertEqual(self.session.handoff["verified"], GOOD["verified"])

    def test_each_field_is_required(self):
        for name in GOOD:
            for bad in ("", "   ", None, 7):
                fields = dict(GOOD, **{name: bad})
                self.assertTrue(any(name in p for p in handoff_problems(fields)), (name, bad))
            missing = {k: v for k, v in GOOD.items() if k != name}
            self.assertTrue(handoff_problems(missing))

    def test_verified_needs_a_number(self):
        self.assertTrue(handoff_problems(dict(GOOD, verified="looks fine to me")))
        self.assertEqual(handoff_problems(dict(GOOD, verified="3 tests pass")), [])

    def test_multiline_and_overlong_rejected(self):
        self.assertTrue(handoff_problems(dict(GOOD, next="a\nb")))
        self.assertEqual(handoff_problems(dict(GOOD, next="x" * 200)), [])
        self.assertTrue(handoff_problems(dict(GOOD, next="x" * 201)))

    def test_rejected_handoff_is_not_recorded(self):
        text, err = T.submit_handoff(dict(GOOD, verified="trust me"), self.session)
        self.assertTrue(err)
        self.assertIsNone(self.session.handoff)

    def test_non_object_rejected(self):
        self.assertTrue(handoff_problems("x"))
        self.assertTrue(T.submit_handoff(None, self.session)[1])

    def test_render(self):
        T.submit_handoff(dict(GOOD), self.session)
        lines = T.render_handoff(self.session.handoff).splitlines()
        self.assertEqual(lines[0], "HANDOFF")
        self.assertEqual(len(lines), 7)
        self.assertTrue(lines[3].startswith("Verified:"))
        self.assertIn("379", lines[3])


class TestStop(Base):
    def test_blocked_until_handoff_then_gives_up(self):
        for _ in range(MAX_NUDGES):
            decision = stop_decision(self.session)
            self.assertFalse(decision.allow)
            self.assertIn("submit_handoff", decision.reason)
        final = stop_decision(self.session)
        self.assertTrue(final.allow)
        self.assertTrue(final.reason)          # allowed, but flagged
        self.assertEqual(self.session.nudges, MAX_NUDGES)

    def test_allowed_after_handoff(self):
        stop_decision(self.session)
        T.submit_handoff(dict(GOOD), self.session)
        decision = stop_decision(self.session)
        self.assertTrue(decision.allow)
        self.assertEqual(decision.reason, "")
        self.assertEqual(self.session.nudges, 1)


if __name__ == "__main__":
    unittest.main()
