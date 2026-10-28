Status: done

# #12 Implementation
- `pyproject.toml` 0.1.0; `src/hoot/__init__.py` reads metadata (fallback `0+unknown`).
- `justfile`: `export-lock`.
- `.github/workflows/release.yml`, `.github/workflows/publish-pypi.yml` (actions pinned by SHA:
  checkout v7.0.1 `3d3c42e5…`, devcontainers/ci v0.3.1900000450 `513af61f…`,
  upload-artifact v7.0.2 `cf430e03…`, download-artifact v8.0.2 `9000827c…` (review round 1), gh-action-pypi-publish v1.14.3 `7245906f…`).
- Tests: `tests/test_version.py`, `tests/test_workflows.py` (stdlib line scan; covers ci.yml too).
- Docs: CHANGELOG.md, docs/release.md, ADR amendment, CC-ci.
- Owner: configure PyPI trusted publisher once; create signed tag; run publish-pypi manually.
