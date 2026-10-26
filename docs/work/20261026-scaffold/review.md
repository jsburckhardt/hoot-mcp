# Review — #1 (round 1 of max 2)

Fresh-context reviewer: 0 blockers, 2 major, 11 minor.

| # | Finding | Resolution |
|---|---|---|
| 1 | docker-outside-of-docker exposes host socket | Removed |
| 2 | checkout persists GITHUB_TOKEN | `persist-credentials: false` |
| 3 | Verify action SHAs | SHAs resolved from release tags via GitHub API |
| 4 | Base image floating tag | Pinned by digest; Dependabot docker updates |
| 5 | Floating/3rd-party features, oh-my-zsh | Dropped shell-history + oh-my-zsh; remaining features on major tags (owner-controlled jsburckhardt/*, devcontainers/*) |
| 6 | hatchling outside lock hashes | Accepted; to record in ADR-6 |
| 7 | No update automation | Added dependabot.yml |
| 8 | PIP_INDEX_URL ineffective | Removed |
| 9 | No timeout/concurrency | Added |
| 10 | build without lock check | Comment; verify runs `uv lock --check` first |
| 11 | Recipe docs | Added |
| 12 | OTel test follow-up | Listed in plan |
| 13 | License | Awaiting owner confirmation |
