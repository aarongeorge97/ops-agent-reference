# ops-agent-reference

[![ci](https://github.com/aarongeorge97/ops-agent-reference/actions/workflows/ci.yml/badge.svg)](https://github.com/aarongeorge97/ops-agent-reference/actions/workflows/ci.yml) [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/aarongeorge97/ops-agent-reference/badge)](https://scorecard.dev/viewer/?uri=github.com/aarongeorge97/ops-agent-reference) [![codeql](https://github.com/aarongeorge97/ops-agent-reference/actions/workflows/codeql.yml/badge.svg)](https://github.com/aarongeorge97/ops-agent-reference/actions/workflows/codeql.yml)

**A small reference agent on the [Claude Agent SDK](https://docs.claude.com/en/api/agent-sdk/overview) (Python) whose rules hold in code, not in the prompt.** It analyses synthetic delivery-lane data, drafts a message, and must end with a structured handoff. The first version passed all 50 of its offline tests. The first live run still found a layer that never ran.

<p align="center"><img src="docs/how-it-works.svg" alt="Three layers must agree before a tool runs: tools offered, a PreToolUse hook that fails closed, and can_use_tool. A Stop hook demands a handoff." width="100%"></p>

**Status: 51 offline tests, and two live runs against a model.** The first live run exposed a real wiring mistake, described below.

## The rules, and where each one is enforced

| Rule | Enforced by |
|---|---|
| The agent cannot send anything | There is no send tool. `draft_message` writes a file marked `STATUS: DRAFT - NOT SENT`. A test asserts the tool modules import no network or subprocess library |
| Only an allowlist of tools | Three layers that must all agree: the tools offered to the model, a `PreToolUse` hook, and `can_use_tool`. `allowed_tools` is left empty on purpose (see below) |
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
python -m unittest discover -s tests  # 51 tests, no model calls
python scripts/mutate.py              # 39/39 injected bugs caught

# A live run needs Claude Code credentials and uses your usage:
python -m opsagent "Compare on-time rates for north-loop and river-run, and draft a note to the lane manager"
```

## What was and was not verified

Verified:

- 51 tests pass on Python 3.14 with `claude-agent-sdk` 0.2.180.
- 39 injected bugs each fail at least one test. They include the hook failing open, the hook watching only `Bash`, permissions bypassed, user settings loaded, symlinks not resolved, a prefix match in place of a path match, and a draft marked as sent.
- The hook and permission callbacks return the shapes the SDK's own types define.

- Two live runs (one model, default settings). The agent read a workspace file, called `lane_stats`, saved a draft marked as not sent, was denied a read of `.env` by the hook, reported "no data" for the empty lane, and ended with an accepted handoff (exit 0).

### What the first live run found

The first version listed every permitted tool in `allowed_tools`. The SDK warned that a tool listed there is approved *before* `can_use_tool` is consulted, so my third layer never ran for any tool the agent could actually call. All 50 offline tests passed, because they called the callback directly instead of asking whether the SDK would.

The fix was to leave `allowed_tools` empty, so every call reaches the callback. A second live run confirmed it: the callback was consulted for both tool calls that got past the hook. A test now fails if the SDK emits that warning, and the mutation script includes the original mistake.

Not verified:

- **Two runs are an existence proof, not a measurement.** I have no pass rate across models, prompts or temperatures.
- In the first run the model wrote that the empty lane was "pending launch", which the data does not say. The tool returned no rate, as designed, but nothing here checks the prose of a draft.
- The stop gate did not fire in either run, because the model handed off unprompted. It is tested offline only.
- Whether `on_failure="block"` blocks when the hook crashes in a live session.
- Python 3.10 to 3.13 locally. CI covers 3.10 and 3.13.

## Known limits

- The credential check is by file name. A secret in `notes.txt` is readable.
- `Glob` can list file names anywhere in the workspace, including the names of credential files.
- The data is three synthetic lanes. Nothing here comes from a real fleet.

## Related

Part of a small stack: [agent-ops-contract](https://github.com/aarongeorge97/agent-ops-contract) (the rules as code), [claude-code-hooks-guard](https://github.com/aarongeorge97/claude-code-hooks-guard) (a fuller `PreToolUse` guard, as a plugin), [agent-eval-harness](https://github.com/aarongeorge97/agent-eval-harness), [injection-guard](https://github.com/aarongeorge97/injection-guard).

MIT license.
