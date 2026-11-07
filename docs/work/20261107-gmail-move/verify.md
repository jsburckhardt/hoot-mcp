# Verify — Gmail move (#60), after review round 1

Status: done

- `devcontainer exec --workspace-folder . bash -lc 'just verify'`: lint, types, tests and build green.
- Tests: 1954 passed.
- New/changed tests: `tests/google/client/test_move.py` (homoglyph labels, `Label_[0-9]+` guard shape,
  re-resolve replaces id at client and transport guard), `tests/google/gauth/test_refresh.py`
  (`gmail_modify_granted`).
- No new dependencies; nothing pushed.
