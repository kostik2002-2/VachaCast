# Direct stream links and mobile HLS explanation — 27 November 2026

The Settings → Плеер сайта card now contains actual MP3 and HLS endpoint links,
not the website/player URL. Each link displays the complete current-origin URL,
opens separately with noopener, and has a labelled Copy button. Paths remain
`/listen/vachacast/radio.mp3` and `/hls/live.m3u8`. No configured station hostname,
new setting or endpoint is introduced. A loopback hint identifies the test
address as local; a public deployment uses its own origin and needs external
reachability for aggregators.

Copy success is reported only after the Clipboard API succeeds. If clipboard
access is unavailable/denied, the visible URL is selected for manual copying,
the limitation is explained and the button becomes available again. Copy buttons
are outside the playback form and cannot submit a mode change. The shared About
script path is kept conditional on the Settings page.

The HLS description is visible before choosing HLS: it explains listening on
the road when mobile service briefly disappears, the benefit of already
downloaded reserve and the roughly ten-minute delay. Existing nominal-schedule,
cold-start and direct-monitor explanations remain. External players manage
their own buffer; this is not an offline survival guarantee.

Only admin/settings.html and admin/settings.js change. Audio processing,
scheduling, public-site code, schema8, credentials and station preferences are
unchanged. The configured build checks and a real browser/stream verification
are recorded alongside the installed result; no backend behavior tests were
added for this reversible UI change.

Link layout uses existing Bootstrap overflow/wrapping utilities and no inline
styles, preserving the administration's strict style-src self policy. The first
markup pass used an inline minimum-width declaration; source review identified
that it would be blocked by CSP and replaced it before final acceptance.

Final runtime source `6bc633e`, VachaCast0.4.0/schema8; static musl SHA256
`2c76dae7f99151c555c9bb8152bfa59b04525198ae5b3a476e3959f44c896983`.
The offline build's48 Rust tests, formatting and Clippy warnings-denied pass.
The isolated install preserves all15 schema8 tables without a migration and
45 existing track records. Delivery/transition preferences, identity, password
and broadcast state remain unchanged. MP3read32768 and actual HLS5second decode
pass; private site/media/covers/trash, protected public station and all unrelated
containers remain unchanged. Coherent backups/rollback are retained privately.

Installed Comet157.0.8103.51 verifies actual clipboard writes for both complete
URLs and readable success messages. Simulated clipboard denial selects the real
URL with an honest manual-copy message; restoring permission allows retry.
Anonymous MP3 fetch returns audio/mpeg and32768bytes, HLS URL returns an actual
EXTM3U/EXTINF manifest. The road/mobile explanation is visible without choosing
HLS. Widths1440/768/390/320 have no horizontal overflow; the mobile card was
visually inspected. About still works; served settings JS matches source; no
JavaScript or CSP errors. Library/playlists/identity/delivery/transitions and
broadcast preferences remain unchanged.
