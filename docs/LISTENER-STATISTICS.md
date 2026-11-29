# Listener statistics

VachaCast 0.5 adds the **Слушатели** card to the right column of Settings.
`GET /admin/api/listener-statistics` requires an owner session and returns current,
today, calendar week (Monday), calendar month and calendar year estimates in
Europe/Moscow (UTC+3). The card refreshes every 30 seconds while visible, and on
returning to the tab. Failed requests preserve prior values and show an error.
The collection start date is displayed; no earlier history is invented.

Only nonempty bodies of successful GET 200/206 audio responses count:
`/listen/vachacast/radio.mp3` and `/hls/*.mp3`. A playlist poll, page view, HEAD,
missing segment or failed upstream does not count. MP3 and HLS use the same
identity: SHA-256 of a persistent random 32-byte salt, normalized client IP and
up to 512 bytes of User-Agent. Raw IPs/User-Agents are never stored. Repeated
segments, reconnects and transport changes deduplicate within each calendar
period. Distinct daily identities are combined using COUNT(DISTINCT), rather
than adding daily counts. Data and salt persist in the existing SQLite backup.
Schema 8 → 9 adds only listener_stats_meta and listener_days; existing settings,
credentials, media, playlists, dates and scheduler records are preserved.

These are estimates of audio delivery, not identified people or confirmed
playback. NAT/shared devices can merge listeners; changing mobile IPs or players
can count one person more than once. HLS prefetches audio, so an offline listener
cannot be observed in real time. **Сейчас ≈** means audio was delivered during
the past 90 seconds; it is deliberately not labelled an exact concurrent count.
Robots and technical checks fetching audio can count. Direct Icecast access,
external caches and relays bypassing these engine endpoints cannot be measured;
a relay is one listener, not its downstream audience. No ten-minute HLS offline
or exact wall-clock guarantee is implied by the statistics.

The authenticated Air monitor now uses `GET /admin/monitor.mp3`, which is excluded
from audience statistics; it streams the same direct audio through existing
session protection. An owner listening through the public site counts normally.
No public listener identity or historical statistics endpoint is exposed.

Forwarded headers are **ignored by default**. When installing behind a reverse
proxy, set `VACHACAST_TRUSTED_PROXIES` to a comma-separated list of explicit proxy IP
addresses. The proxy must overwrite/sanitize X-Forwarded-For. The engine walks
that header from the trusted direct peer, right to left, stopping at the first
untrusted hop; malformed chains fall back to the peer IP. Never trust arbitrary
clients. No current deployment proxy settings are changed by this feature.

Collection uses bounded in-memory maps (10,000 identities/pending day entries),
15-second SQLite batches and 400 days of daily rows, enough for the current
calendar year including leap years. Capacity pressure is reported in the card;
counts may be incomplete. An abrupt crash may lose the most recent unflushed
batch. A failed database flush retains pending entries for retry. Audio bytes
and headers are not transformed by the observer. No added service, dependency,
audio encoding or scheduler setting is required.

Validation: Rust tests cover calendar/year/week boundaries, midnight,
deduplication, backup/restart, retention and proxy trust. Run the disposable HTTP
check with `python tools/listener_statistics_test.py --binary /path/to/vachacast-engine`.
It uses generated synthetic audio and random loopback ports, and checks real
MP3/HLS GET/Range, excluded requests, owner-only API/monitor, unchanged audio bytes,
schema migration, restart and backup. It never contacts an existing station.
