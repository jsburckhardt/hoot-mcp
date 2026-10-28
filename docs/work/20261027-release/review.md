Status: done

# Review — #12 (round 1)
Findings → resolutions:
1. Tag could point at any commit → `build` refuses unless the tag commit is an ancestor of `origin/main` (`fetch-depth: 0`, `git merge-base --is-ancestor`). Tag signing documented as advisory (tag rulesets unavailable on free private repo).
2. Repo code ran with `contents: write` → split into `build` (read; devcontainer verify/build/export-lock, SHA256SUMS → job summary, workflow artifact) and `release` (write; no checkout/devcontainer; downloads artifact, `sha256sum -c --strict`, `gh release create --verify-tag`).
2'. PyPI could receive assets swapped after release → publish downloads the `dist-<tag>` artifact of the successful `release.yml` run for the tag's commit (`gh run download`) and `cmp`s its SHA256SUMS with the release's; sums in job summary. Needs job-level `actions: read` (artifact download in a private repo) — deviation from "contents+id-token only", recorded. Residual risk (write-access actor) in ADR amendment + docs/release.md.
3. Publish runnable from any ref → job `if: github.ref == 'refs/heads/main'`; real gate = write access; follow-up: environment with required reviewer when public/Pro.
4. (merged with 2).
5. CHANGELOG overclaimed pinning → devcontainer features on major tags / base image not digest-pinned; follow-up noted.
6. `--constraints` does not enforce hashes → docs/release.md + README: `uv venv`, `uv pip install --require-hashes -r requirements.lock`, `uv pip install --no-deps` the verified wheel.
7. Loose filename globbing → exactly one `hoot_mcp-$v.tar.gz` and one `hoot_mcp-$v-*.whl` (build, release, publish).
8. Loose tag regex → PEP 440 normalised `^v[0-9]+\.[0-9]+\.[0-9]+((a|b|rc)[0-9]+)?$` in both workflows.
9. Publish permissions top-level → `permissions: {}`; job-level only.
10. `tests/test_workflows.py`: no `${{` in `run:`, inputs only via `env:`, `contents: write` only in `jobs.release`, publish default `{}`, `id-token` only in publish job, build/release split + merge-base check, tag regex, publish guards.
11. CC-ci + ADR amendment: signing advisory, "checksum-cross-checked", residual risk, follow-ups (environments, tag rulesets, immutable releases, attestations — unavailable on free private repo).

## Round 2
No blockers/majors (ancestry check, job split, publish cross-check, permissions, regex, filename checks verified). Minors noted: artifact retention (~90 days) bounds how late a release can be published (fails closed); draft releases report as 'no release' (fails closed).
