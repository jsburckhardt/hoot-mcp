Status: done

- `auth/core._newest_access_token`: `cache.search(..., now=0)`; comment cites #48.
- Regression test with an expired cached token (red without fix, green with).
- Live evidence: both Outlook accounts showed 7 tools / 'Granted scopes: none' after expiry on v0.3.0 and v0.4.0; cache metadata showed one expired AT with `Mail.ReadWrite` target.
