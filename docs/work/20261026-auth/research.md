Status: done

# Research — #6 Auth: device code login, keyring cache, `hoot login|logout|status`

Binding: ADR auth-token-storage, ADR scope-capability-model, ADR errors-logging, CC-auth, CC-cli, CC-config, CC-logging.

Findings (measured in devcontainer, msal 1.39.0, keyring 25.7.0):
- `ClientApplication._decorate_scope` raises `ValueError` ("You cannot use any scope value that is reserved") for `openid`, `profile`, `offline_access`, and always adds them itself. So hoot passes `required_scopes(...) - {offline_access, openid, profile}` = `Calendars.Read Mail.Read`; a refresh token is still issued.
- `acquire_token_silent` cache hits return no `scope` key; the response `scope` is stored by MSAL as the AccessToken entry `target`. Granted scopes are read from there (no token decoding).
- `acquire_token_silent` returns `None` when no refresh token applies, or an error dict (`invalid_grant`, `interaction_required`) → both `auth_required`.
- `PublicClientApplication(...)` performs authority discovery over the network at construction → tests never construct a real app (`core._build_app` replaced; socket connect blocked by an autouse fixture).
- Default backend in the bare devcontainer is `keyring.backends.fail.Keyring` (priority 0) → refused. `ChainerBackend.backends` is a classproperty filtered by priority > 0.
- Dependency tree added by msal + keyring (`uv tree --no-dev`): msal → cryptography (cffi, pycparser), pyjwt[crypto], requests (certifi, charset-normalizer, idna, urllib3); keyring → jaraco-classes/context/functools, more-itertools, jeepney, secretstorage. Both already approved in ADR runtime-stack.

Risks: keyring calls can hang on a locked/absent D-Bus session → bounded by `HOOT_KEYRING_TIMEOUT` in a daemon thread (a hung thread is abandoned, not joined).
