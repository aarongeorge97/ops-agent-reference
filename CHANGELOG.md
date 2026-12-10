# Changelog

## 0.1.1 (2026-12-10)

- **Supply-chain hardening.** Every GitHub Action is pinned to a commit SHA; workflows default to read-only tokens; Dependabot keeps the pins current.
- **OpenSSF Scorecard** runs weekly and on every push to `main`, and publishes its score (badge in the README).
- **CodeQL** scans the Python code and the workflows themselves (`security-extended` queries).
- **Ruff** lint in CI (`ruff.toml`): pyflakes, bugbear, pyupgrade, import order, and pylint errors.

## 0.1.0 (2026-12-10)

Reference agent on the Claude Agent SDK. Fixed after the first live run: allowed_tools auto-approved tools before can_use_tool was asked, so the third permission layer never ran. 51 tests; 39 injected bugs caught; 2 live runs.
