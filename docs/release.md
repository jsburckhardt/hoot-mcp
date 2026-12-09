# Releasing and consuming hoot-mcp

Decision: [ADR-20261026-release-telemetry](architecture/adrs/ADR-20261026-release-telemetry.md). Workflows: CC-ci.

## Release procedure (owner)
0. **Before the first public tag (v0.7.0), in this order:** make the repo public, then create the `pypi`
   environment (step 4), and only then push the `v0.7.0` tag. Attestations are unavailable on free private
   repos and the `release` job fails closed (no `if:` workaround), so a tag pushed while private yields no release.
1. **PR:** bump `version` in `pyproject.toml` (the only version source; `hoot.__version__` reads package
   metadata) and add a `CHANGELOG.md` entry. Merge after the normal gates.
2. **Tag (owner only — agents never tag):** on a commit that is on `main` (the workflow refuses otherwise).
   Signing the tag is **advisory**: a free private repo cannot enforce tag signatures (tag rulesets), so
   the workflow does not check it.
   ```
   git tag -s vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```
3. **Build + release:** `.github/workflows/release.yml` runs on the tag in two jobs.
   - `build` (`contents: read`): fails unless the tag is `vX.Y.Z[aN|bN|rcN]`, equals `v<pyproject version>` and its
     commit is an ancestor of `origin/main`; runs `just verify` + `just export-lock` in the devcontainer; requires
     exactly `hoot_mcp-X.Y.Z.tar.gz`, one `hoot_mcp-X.Y.Z-*.whl` and `requirements.lock`; writes `SHA256SUMS`
     (also to the job summary) and uploads `dist-vX.Y.Z` as a workflow artifact.
   - `release` (`contents: write`, runs no repo code): downloads the artifact, verifies `SHA256SUMS`, and creates the
     GitHub Release with `--verify-tag` (prerelease if the version has a suffix).
4. **PyPI trusted publisher (once):** on pypi.org → *Publishing* → add a pending/trusted publisher:
   project `hoot-mcp`, owner `jsburckhardt`, repository `hoot-mcp`, workflow `publish-pypi.yml`, environment `pypi`.
   On GitHub, create the `pypi` environment (Settings → Environments) with the owner as required reviewer.
5. **Publish:** Actions → *publish-pypi* → *Run workflow* from `main` with `tag = vX.Y.Z` (the job is skipped on
   any other ref). It refuses unless the tag is a published (non-draft) GitHub Release; downloads the release
   assets; downloads the `SHA256SUMS` build artifact of the successful `release.yml` run for that tag (matched by the
   tag's commit SHA) and requires it to equal the release's `SHA256SUMS` (detects assets swapped after release);
   verifies the checksums; prints them to the job summary; checks the build provenance attestation of the sdist and
   wheel (`gh attestation verify`, signer `release.yml`); waits for the owner's approval of the `pypi` environment;
   and uploads those bytes to PyPI via OIDC (no tokens).
   The `release` job attests both files (`actions/attest-build-provenance`). Attestations and environment
   reviewers need the public repo.

## Residual risk and follow-ups
- **The real gate is write access.** Anyone with write access can push a tag, dispatch `publish-pypi` or edit
  workflows on `main`; an actor with write access could also delete and re-run a release and its artifact
  consistently. The cross-check detects asset swaps by others, not a malicious maintainer. Keep write access to
  the owner.
- Still to adopt (owner settings): tag rulesets (signed, owner-only `v*` tags); immutable releases.
  Done with going public (#45): `pypi` environment with required reviewer; artifact attestations.

## Consuming (hash-enforced)
`bash scripts/install.sh [vX.Y.Z] [prefix]` does the steps below (prefix `~/.local/share/hoot-mcp/vX.Y.Z`,
validated tag, advisory signed-tag warning, `--strict` checksums). Manually:
```
gh release download vX.Y.Z --repo jsburckhardt/hoot-mcp --dir hoot-release
cd hoot-release && sha256sum -c SHA256SUMS && cd ..
uv venv ~/.local/share/hoot-mcp/venv --python 3.12
VIRTUAL_ENV=~/.local/share/hoot-mcp/venv uv pip install --require-hashes -r hoot-release/requirements.lock
VIRTUAL_ENV=~/.local/share/hoot-mcp/venv uv pip install --no-deps hoot-release/hoot_mcp-X.Y.Z-py3-none-any.whl
~/.local/share/hoot-mcp/venv/bin/hoot --version
```
`requirements.lock` is exported from `uv.lock` with `--hash` entries for every runtime dependency;
`--require-hashes` makes uv refuse anything not matching them, and `--no-deps` installs the checksum-verified
wheel without resolving further. Point your MCP client at `~/.local/share/hoot-mcp/venv/bin/hoot`.
Note: `uv tool install hoot-mcp==X.Y.Z --constraints requirements.lock` pins versions but does **not**
enforce the hashes. Checksums detect corrupted or mismatched downloads, not a compromised release: trust rests on
the GitHub repo and the (advisory) signed-tag check.

## Verifying checksums
```
gh release download vX.Y.Z --repo jsburckhardt/hoot-mcp
sha256sum -c SHA256SUMS
```
Compare the wheel/sdist hashes with those shown on PyPI for the same version — they must match.

> Publish within the workflow-artifact retention window (default 90 days) after the release run; after that the cross-check artifact is gone and publishing fails closed — cut a new patch release instead.
