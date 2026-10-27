Status: done

# Research — #8 read-only mail tools

- Scope `Mail.Read` only; capability `mail.read` (READ, always registered when deps exist).
- Graph v1.0: `GET /me/mailFolders`, `/me/mailFolders/{id}/childFolders`, `/me/mailFolders/{id|wellKnownName}/messages`,
  `/me/messages/{id}`, `/me/messages?$search="…"`. `Prefer: outlook.body-content-type="text"` returns text bodies.
- Constraints: `$search` cannot be combined with `$filter`/`$orderby` on messages; when `$filter` and `$orderby` are
  combined, the `$orderby` properties must appear first in `$filter` (else `InefficientFilter`). `$skip` is unsupported
  with `$search`, so paging uses a `before` timestamp instead of an opaque cursor.
- Risks: prompt injection via subject/body/names/folder names → CC-sanitiser envelope; id path injection →
  `validate_id`; error bodies may contain content → fixed messages only.
- Open: `/me/mailFolders` hides hidden folders (`includeHiddenFolders` not used); ordering of `isRead`-only filter.
