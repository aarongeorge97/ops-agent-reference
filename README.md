# ops-agent-reference

[![ci](https://github.com/aarongeorge97/ops-agent-reference/actions/workflows/ci.yml/badge.svg)](https://github.com/aarongeorge97/ops-agent-reference/actions/workflows/ci.yml)

A small reference agent on the [Claude Agent SDK](https://docs.claude.com/en/api/agent-sdk/overview) (Python) that shows how to make an agent's rules hold in code instead of in the prompt. It analyses synthetic delivery-lane data, drafts a message, and must end with a structured handoff.

**Status: the policy, tools and SDK wiring are tested offline (50 tests). The agent has not been run against a live model.** See "What was and was not verified".

## The rules, and where each one is enforced

| Rule | Enforced by |
|---|---|
| The agent cannot send anything | There is no send tool. `draft_message` writes a file marked `STATUS: DRAFT - NOT SENT`. A test asserts the tool modules import no network or subprocess library |
| Only an allowlist of tools | Three layers that must all agree: the tools offered to the model, a `PreToolUse` hook, and `can_use_tool` |
| A crashed guard blocks, it does not allow | The hook is registered with `on_failure="block"` |
| Reads stay in the workspace | Paths are resolved through symlinks before the check. Credential-looking file names are refused. `Grep` is not offered, because searching a directory reads every file in it |
| No invented numbers | `lane_stats` returns `on_time_pct: null` for a lane with no stops |
| Every job ends in a handoff | A `Stop` hook blocks stopping until `submit_handoff` is accepted. `verified` must contain a number |
| The stop gate cannot loop forever | After two reminders the agent may stop, and the run exits with status 2 |
| Nothing from the host leaks in | `setting_sources=[]` and `strict_mcp_config=True`: no user settings, hooks or MCP servers |

## Layout

```
opsagent/policy.py    pure decisions: allowlist, paths, handoff validation, stop gate (no SDK import)
opsagent/tools.py     the three tools as plain functions (no SDK import)
opsagent/agent.py     ClaudeAgentOptions: tools, hooks, can_use_tool
opsagent/__main__.py  CLI
scripts/mutate.py     injects 39 bugs, one at a time, and checks the tests notice
```

Keeping policy free of the SDK means it can be tested without a model, and the wiring tests then call the real hook callbacks and read the real options object.

## Run

```bash
pip install claude-agent-sdk          # Python 3.10+
python -m unittest discover -s tests  # 50 tests, no model calls
python scripts/mutate.py              # 39/39 injected bugs caught

# A live run needs Claude Code credentials and uses your usage:
python -m opsagent "Compare on-time rates for north-loop and river-run, and draft a note to the lane manager"
```

## What was and was not verified

Verified:

- 50 tests pass on Python 3.14 with `claude-agent-sdk` 0.2.180.
- 39 injected bugs each fail at least one test. They include the hook failing open, the hook watching only `Bash`, permissions bypassed, user settings loaded, symlinks not resolved, a prefix match in place of a path match, and a draft marked as sent.
- The hook and permission callbacks return the shapes the SDK's own types define.

Not verified:

- **No live run.** I have not confirmed how a real model behaves under these rules, or that the installed CLI honours every option as documented (`on_failure="block"` in particular needs a recent CLI).
- The stop gate's behaviour in a live session.
- Python 3.10 to 3.13 locally. CI covers 3.10 and 3.13.

## Known limits

- The credential check is by file name. A secret in `notes.txt` is readable.
- `Glob` can list file names anywhere in the workspace, including the names of credential files.
- The data is three synthetic lanes. Nothing here comes from a real fleet.

## Related

Part of a small stack: [agent-ops-contract](https://github.com/aarongeorge97/agent-ops-contract) (the rules as code), [claude-code-hooks-guard](https://github.com/aarongeorge97/claude-code-hooks-guard) (a fuller `PreToolUse` guard, as a plugin), [agent-eval-harness](https://github.com/aarongeorge97/agent-eval-harness), [injection-guard](https://github.com/aarongeorge97/injection-guard).

MIT license.
