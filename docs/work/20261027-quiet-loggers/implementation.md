Status: done

# Implementation — #31
- `hoot.logging.quiet_third_party()` (extracted from `setup_logging`); `server._redact_root_handlers()` calls it.

## Live verification (2026-10-27, owner's Outlook.com account, dev keyring) — metadata only
- `hoot status`: granted `Calendars.Read Mail.Read openid profile`.
- 7 read tools registered. Mail: folders (11 / 20 with children), cursor paging, `unread_only` + `$orderby` + `le` filter accepted,
  well-known `Inbox`/`sentitems`/`archive`/`junkemail` work, `get_message` body returned as text (`body_was_html=False`), `$search` works.
- Calendar: calendarView with `$orderby=start/dateTime` accepted; types `singleInstance`, `occurrence`, `exception`;
  `Prefer: outlook.timezone="Australia/Melbourne"` honoured; date-only range works; truncation + `scan_capped`/`scanned_until` correct;
  `@odata.nextLink` (`$skip`) passes the allowlist.
- All user text inside Envelopes. `hoot serve` at `HOOT_LOG_LEVEL=DEBUG`: no Graph host/search term on stderr; stdout JSON-RPC only.
- Found: embedding `build_server` without `setup_logging` leaked URLs → fixed here.
