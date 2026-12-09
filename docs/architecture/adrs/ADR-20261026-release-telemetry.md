# ADR-20261026-release-telemetry: SemVer releases via PyPI trusted publishing; no telemetry

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-runtime-architecture (issue #2)
- **Supersedes:** —

## Context
Consumers (Hermes) must run audited, immutable versions. `mcp` depends on `opentelemetry-api`, which is a no-op without an SDK/exporter.

## Decision
We will:
- Tag releases `vMAJOR.MINOR.PATCH` (signed tags); Hermes pins an exact version.
- Build sdist+wheel in CI on tags; publish to PyPI as `hoot-mcp` via **trusted publishing (OIDC)**, gated by a manual environment approval — no stored PyPI tokens.
- Wheels declare compatible ranges (`>=tested,<next major`); each release also publishes a hash-pinned `requirements.lock` (exported from `uv.lock`) and docs install with `uv tool install hoot-mcp==X.Y.Z --constraints requirements.lock` for exact, audited deps.
- Ship **no telemetry**: never install an OpenTelemetry SDK/exporter; a test asserts `opentelemetry.sdk` is not importable and no OTel exporter entry points are installed.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| API token secret | Simple | Long-lived secret | OIDC is safer |
| Auto-publish on merge | Fast | No human gate | Owner decides releases |

## Consequences
- Positive: Immutable, attributable releases.
- Negative / trade-offs: Release requires PyPI trusted publisher setup by owner.
- Follow-ups: #12 release workflow; #7 telemetry test.

## Amendments
- **2026-10-27 (#12):** The repo is private on a free plan, so GitHub environments with required reviewers are
  unavailable. The human gate is instead a separate **manually-triggered** `publish-pypi.yml`
  (`workflow_dispatch`, input `tag`), runnable only by users with write access. Tag pushes run `release.yml`,
  which builds in the devcontainer and attaches sdist, wheel, `requirements.lock` and `SHA256SUMS` to a GitHub
  Release (job-scoped `contents: write`). `publish-pypi.yml` (`id-token: write`, `contents: read`) refuses
  unless the tag is a published release, downloads **those assets** and verifies `SHA256SUMS` before publishing,
  so PyPI receives the release's bytes rather than a rebuild. Procedure: `docs/release.md`.
- **2026-10-27 (#12, review round 1):** `release.yml` is split into `build` (`contents: read`; devcontainer
  verify/build/lock, exact filename checks, `SHA256SUMS`, workflow artifact) and `release` (`contents: write`; runs
  no repo code; verifies `SHA256SUMS` and creates the release with `--verify-tag`). `build` refuses tags whose
  commit is not an ancestor of `origin/main` and tags not matching normalised PEP 440 `vX.Y.Z[aN|bN|rcN]`.
  `publish-pypi.yml` has top-level `permissions: {}`, runs only from `main`, and its job alone holds
  `contents: read`, `actions: read` (artifact download) and `id-token: write`; it requires the release-asset
  `SHA256SUMS` to equal the build artifact of the successful `release.yml` run for the tag's commit, so PyPI gets
  **checksum-cross-checked** bytes. **Tag signing is advisory** — not enforceable on a free private repo.
  **Residual risk:** an actor with write access can still push tags, dispatch publishing or alter workflows and
  artifacts consistently; the real gate is keeping write access to the owner. Follow-ups when public/paid:
  `pypi` environment with required reviewer, tag rulesets, immutable releases, artifact attestations.
- **2026-12-09 (#45, going public):** `release.yml`'s `release` job (no repo code) now also holds `id-token: write` +
  `attestations: write` and runs `actions/attest-build-provenance` (SHA-pinned) on the sdist and wheel.
  `publish-pypi.yml`'s job uses `environment: pypi` (owner = required reviewer; the PyPI trusted publisher names
  this environment) and, with `attestations: read`, runs `gh attestation verify <file> --repo <repo>
  --signer-workflow <repo>/.github/workflows/release.yml` for both files before upload. Both controls need the
  **public repo** (attestations and environment reviewers are unavailable on free private repos), so they take
  effect when the repo goes public; the first PyPI release is v0.7.0. Tag rulesets and immutable releases remain
  owner settings (#45).

## Related
- Core-components: CC-ci, CC-dependencies
- ADRs: ADR-20261026-supply-chain-pinning
