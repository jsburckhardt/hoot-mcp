Status: done

# Review — #11 (round 1)
Findings → resolutions:
1. Install section described a release that does not exist yet → marked "from v0.1.0 (see docs/release.md)"; working paths today: clone + `uv sync --locked`, or `uv tool install git+…@<full-commit-sha>`.
2. Single "100 items" limit was wrong → mail ≤50 messages per call; events/folders ≤100 (`MAX_LIST`, `MAX_FOLDERS`, calendar `MAX_LIMIT`).
3. T1 residual understated → "High (inherent)"; marking cannot stop an LLM following injected instructions; exfiltration via other agent tools; least-tool agents.
4. T8/T9 claims uncited → cite `tests/test_no_telemetry.py`, `SEARCH_SCAN_LIMIT` (+ calendar tests), `test_wrap_is_linear_on_bracket_runs`.
5. Keyring wording vague → exact allowlist (SecretService, libsecret, macOS; `ALLOWED_BACKENDS`); all others refused.
6. DBUS example hard-coded uid 1000 → `<your-uid>` placeholder.
7. Missing operational advice → README "Security notes": client logs/transcripts hold mail content, revoke consent if compromised, `hoot logout` on shared machines, least-tool agents.
8. request-id claim checked against `graph/errors.py`/`client.py` → it is appended to tool error messages and logged at WARNING (request-id or client-request-id header); wording fixed.
9. T2 residual → headless always-unlocked keyring called out.
