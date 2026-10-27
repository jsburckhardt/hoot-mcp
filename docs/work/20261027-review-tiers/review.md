Status: done

# Review — #32 (round 1)
0 blockers; 5 high, 3 medium, 2 low — resolved:
1. Tests were low (could weaken guarantees) → only NEW non-security tests are low; modified → medium; security tests/conftest/fakes/injection/leak/guard tests → high.
2. llms.txt and CC docs were low (agent instructions) → high.
3. Classifier gameable via base / empty diff → merge-base with PR base computed in CI; empty diff = error.
4. Renames/deletions/modes invisible → `--raw --no-renames -z`; deletions outside docs/work, mode changes, symlinks/submodules → high; moves count both paths.
5. Unlisted src defaulted to medium → `src/hoot/**` defaults high with explicit medium list; cli/deps/base/.gitignore/.python-version/SECURITY.md high.
6. "Always high" unenforced → added src lines scanned for scopes/write verbs/tokens/keyring/HOOT_ALLOW → high; checklist in template.
7. fnmatch fragile → explicit lowercase prefix/file matching; case-variant tests.
8. No backstop → CI computes and logs the tier; agent merges only on CI `low`; CODEOWNERS deferred to public (no enforcement on free private repo) — recorded.
9. Template gaps → escalation checklist, look-here required for all tiers, merge rationale field.
10. Reactive rollback → weekly owner sample of agent-merged PRs + digest lists added tests.

## Round 2
1 major: CI ran the PR's own classifier (`just risk` → PR's justfile/scripts), so a PR could rewrite it and report low → CI now runs `scripts/risk.py` from the base branch with the runner's python, outside the devcontainer; missing classifier on base → high.
