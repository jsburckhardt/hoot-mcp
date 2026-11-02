Status: done

# #48 Granted scopes lost after access-token expiry
Research folded in: MSAL 1.39 `TokenCache.search` skips and deletes expired AccessToken entries (`now` defaults to current time). hoot derives granted scopes from the newest AccessToken `target`, so after ~1h `granted_scopes` was empty: `mark_read` not registered at serve start, `hoot status` showed none, silent refresh dropped Mail.ReadWrite.

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | Read newest AT including expired (`now=0`) | `tests/auth/test_auth.py::test_granted_scopes_survive_expired_access_token` (fails without the fix) |
| AC-2 | v0.4.1 + CHANGELOG | CHANGELOG |
