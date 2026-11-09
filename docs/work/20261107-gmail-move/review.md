# Review round 1 — Gmail move (#60)

Status: done

| # | Finding | Resolution |
|---|---------|------------|
| 1 | `resolve_move_label` used `casefold`, so non-ASCII homoglyph labels (Kelvin sign U+212A, long s U+017F) could match or make the real label ambiguous | Label names that do not fullmatch `MAIL_FOLDER_NAME_RE` are ignored; request name must also match it; comparison is ASCII-lowercase only. Tests: `test_resolve_ignores_homoglyph_labels`, `test_resolve_homoglyph_only_is_not_found`, `test_resolve_rejects_homoglyph_request_name` |
| 2 | Grow-only resolved-id set kept stale ids allowed after rename/re-resolve | `_move_labels` is now `dict[name_key, id]` (latest resolution per configured name); client check and transport guard accept only current values. Tests: `test_re_resolve_replaces_old_id`, `test_guard_transport_uses_only_current_ids` |
| 3 | Gmail move retry policy undocumented | CHANGELOG + ADR Amendment (g): idempotent, ≤3 retries on 429/503/rate-limit 403 only with `Retry-After`; README too |
| 4 | Thread stays in Inbox if other messages keep `INBOX` | README, CHANGELOG, threat model T3b, ADR (h) |
| 5 | ADR (f) budget wording | Label lookup bounded by client deadline, not the 60 s move budget |
| 6 | Guard should require user-label id shape | `USER_LABEL_ID_RE = Label_[0-9]+` enforced in guard and at resolution. Tests: `test_guard_requires_user_label_id_shape`, `test_resolve_rejects_non_user_shaped_id` |
| 7 | T3b requirements per provider not stated up front | T3b mitigation now opens with flag + allowlist + consent for both providers |
| 8 | `mail_mark_granted` name misleading for move | New `hoot.google.oauth.gmail_modify_granted` (used in status); `mail_mark_granted` kept as compat alias; docstring in `auth.core` notes it also gates move |

AGENTS.md untouched.

## Round 2
No blockers/majors; all round-1 resolutions verified (ASCII-only matching + name filter, shared name→id map in client and guard, `Label_[0-9]+` shape, docs).
