# Releasing and consuming hoot-mcp

Decision: [ADR-20261026-release-telemetry](architecture/adrs/ADR-20261026-release-telemetry.md). Workflows: CC-ci.

## Release procedure (owner)
1. **PR:** bump `version` in `pyproject.toml` (the only version source; `hoot.__version__` reads package
   metadata) and add a `CHANGELOG.md` entry. Merge after the normal gates.
2. **Tag (owner only — agents never tag):** on the merged `main` commit
   ```
   git tag -s vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```
3. **Build:** `.github/workflows/release.yml` runs on the tag: fails unless the tag equals `v<pyproject version>`,
   runs `just verify` + `just export-lock` in the devcontainer, writes `SHA256SUMS` and creates a GitHub Release
   (prerelease if the version has a suffix) with the sdist, wheel, `requirements.lock` and `SHA256SUMS`.
4. **PyPI trusted publisher (once):** on pypi.org → *Publishing* → add a pending/trusted publisher:
   project `hoot-mcp`, owner `jsburckhardt`, repository `hoot-mcp`, workflow `publish-pypi.yml`, environment *(none)*.
5. **Publish:** Actions → *publish-pypi* → *Run workflow* with `tag = vX.Y.Z`. It refuses unless the tag is a
   published (non-draft) GitHub Release, downloads the release assets, verifies `SHA256SUMS`, and uploads those
   exact bytes to PyPI via OIDC (no tokens).

## Consuming (pin exactly)
```
curl -LO https://github.com/jsburckhardt/hoot-mcp/releases/download/vX.Y.Z/requirements.lock
uv tool install hoot-mcp==X.Y.Z --constraints requirements.lock
```
`requirements.lock` is exported from `uv.lock` with `--hash` entries for every runtime dependency.

## Verifying checksums
```
gh release download vX.Y.Z --repo jsburckhardt/hoot-mcp
sha256sum -c SHA256SUMS
```
Compare the wheel/sdist hashes with those shown on PyPI for the same version — they must match.
