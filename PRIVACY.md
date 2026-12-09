# Privacy policy

Last updated: 2026-12-09

hoot-mcp ("hoot") is open-source, self-hosted software. You install and run it on your own machine with an
OAuth app you register yourself (Microsoft or Google). There is no hoot service: the author operates no
servers and receives nothing from your use of hoot.

## What hoot accesses
Only what you consent to on Microsoft's or Google's sign-in screen, and only while you run it: mail and
calendar data of your own account (read-only by default; marking read and moving mail only if you enable
them). hoot passes this data over stdio to the MCP client (AI agent) you connect it to on your machine.

## Where data goes
- **Between your machine and Microsoft Graph or Google APIs only** (Gmail, Google Calendar, sign-in).
- **Tokens** are stored in your operating system's keyring on your machine.
- **No telemetry, analytics or crash reporting.** hoot stores no mail or calendar content and logs no
  content, tokens or message ids.
- **The author collects no data** and cannot see your tokens, mail or calendar.

What your MCP client or AI provider does with the data hoot returns is governed by their policies, not this one.

## Google user data
hoot's use and transfer of information received from Google APIs adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements. Google user data is used only to provide hoot's features to you on
your machine; it is not sold, not used for advertising, not transferred to the author or any third party,
and not used to train AI/ML models by hoot.

## Revoking access
- `hoot logout` deletes the local tokens (for Google it also revokes the grant).
- Microsoft: <https://account.live.com/consent/Manage>
- Google: <https://myaccount.google.com/permissions>

## Contact
Questions: open an issue at <https://github.com/jsburckhardt/hoot-mcp/issues>. Security reports: see
[SECURITY.md](SECURITY.md).
