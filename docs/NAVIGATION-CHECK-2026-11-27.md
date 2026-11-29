# VachaCast navigation correction — 27 November 2026

The old pages hid session actions and most content while independent shell/page
session requests ran. A global no-store override also prevented caching embedded
branding, styles and scripts.0.2.1 validates HTML sessions on the server, embeds
private bootstrap, keeps the authenticated header visible and fingerprints
cacheable static assets. No database migration or audio change is included.

Validation:37 Rust tests, fmt, clippy all-targets with warnings denied, release
build; same checks and static musl release in the owner's offline WSL cache.
`tools/navigation_test.py` used an isolated temporary database, synthetic MP3 and
real Chromium158.0.8127.0. Six actual header clicks under150ms latency and128KiB/s
had zero session fetches, zero login redirects, zero visible whole-page auth
placeholders and no hidden session actions. At the last warm transition, all six
listed static assets had transferSize0. First visits can still download new
page-specific assets; this is not an instant-navigation or SPA claim.

All five pages fit1440/390/320px. Back restored unsaved form text; logout protected
the settings route again. HTTP checks verified303,401,403, safe encoded Unicode
identity, private no-store and public versioned caching/ETag304. Existing settings
regression passed schema5→6 preservation, password rotation/restart/revocation,
SQLite export, CSRF/Origin/stale-revision checks and all five pages at five widths.
No paid API, source publication or separate public station modification.

See [validation/navigation.json](validation/navigation.json) for machine-readable
results. Deployment/Comet verification is recorded separately after installation.

The synthetic broadcast regression also passed durable pause/resume/schedule and
browser-control checks;920 HLS music frames matched source MP3 frames exactly,
with source bytes unchanged.
