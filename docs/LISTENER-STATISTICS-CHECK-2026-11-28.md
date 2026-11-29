# Listener statistics verification — 28 November 2026

Runtime source `1e60bd7573317a0286ec2165bbaa739428900e84`, VachaCast 0.5.0,
SQLite schema 9. Static musl binary SHA-256:
`8559fc14d428b8412bf6585eb54655fa81765a8cedb449515675e07effe3abf4`.

Implemented right-column Settings card with current/today/calendar week/month/year
listener estimates, 30-second foreground refresh, start date and explicit
measurement limitations. Both successful public audio endpoints feed one salted
identity estimator. Authenticated Air monitor uses a separate protected route.
No external service or dependency is added; audio bytes and scheduler are unchanged.

Validation completed:

- Cloud 51 Rust tests pass; formatting, warnings-denied Clippy and JavaScript
  syntax pass. Existing migration tests also pass against schema 9.
- Windows offline WSL pipeline: 51 Rust tests, formatting, warnings-denied Clippy
  and static musl release complete successfully with the hash above.
- Disposable HTTP fixture uses actual generated MP3, random loopback ports and
  its own fake upstream. Schema 8→9 preserves every prior table; anonymous stats
  API/monitor return 401. MP3, HLS, Range and repeated connections share a daily
  identity; differing players count separately; spoofed untrusted forwarding
  cannot change the observed address. HEAD, playlist polls and 404 do not count.
  Audio bytes match the source exactly. Owner monitor is excluded. SQLite export
  and restart retain counts and salt. Tests also cover midnight, Monday/year
  boundaries, retention and reconnected identities.
- Isolated test installation only: preflight pins prior binary, coherent backups
  and rollback retained privately. All 15 old tables survive migration unchanged
  before resume, with 45 existing track rows. Credentials/identity, playlist
  memberships/dates, delivery and transition preferences and broadcast intent
  remain unchanged. MP3 reads 32768 bytes; HLS decodes for 5 seconds. Existing
  site/media/covers/trash/environment/config and separate public station and all
  other containers are unchanged. Loopback/nonroot/read-only/cap-drop retained.

Limits: totals are unique salted IP+User-Agent estimates of successful audio
retrieval, not verified humans or exact simultaneous playback. HLS prefetch,
mobile IP changes, shared addresses, technical audio checks, relays and caches
can affect counts. No historical data is backfilled. Current uses a 90-second
activity window. Current state resets on engine restart; historical totals do
not. Database batches run every 15 seconds, with a possible recent-batch loss on
abrupt failure; storage retains 400 days, and bounded collector capacity warns
when incomplete. Proxy trust must be configured for a public reverse proxy;
this test deployment's proxy configuration was not changed.

Installed Comet 157.0.8103.51 passes actual API-to-card value checks, right-column
placement, real 30-second automatic refresh, simulated 503 preserving prior values
and recovery, authenticated monitor audio without a count increment, shared About
page regression and served asset hashes. Widths 1440/768/390/320 have no overflow;
the 390-pixel card was visually inspected. No JavaScript/CSP errors and no owner
settings/library/playlist/broadcast changes. The first browser harness run reached
the layout checks but failed on its own incorrect broadcast JSON nesting; the
corrected harness completed all checks. No application change was required.

Runtime is installed only in the isolated test project; no push or public switch.

