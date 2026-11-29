# Owner-selected delivery verification — 27 November 2026

VachaCast0.4.0 / SQLite8, runtime source `f830b92`. Static Linux musl binary
SHA256 `a04264c4f41afcb7d37e42465851aa00ec16fed8acd720044e0210842a3aefba`.

48 Rust tests, formatting and Clippy with warnings denied pass. Coverage includes
default/restart/CAS validation, every old table preserved by schema7→8 migration,
repeated mode switches without date or playlist revision changes, terminal
played/skipped status, after-end selection, offset-aware forecasts and untouched
interval counters. Re-enabling a pending HLS event with a past compensated time
is rejected; direct-mode legacy catch-up behavior is preserved.

`tools/delivery_integration_test.py --warmup` uses actual HTTP, random loopback
ports, real Icecast and synthetic MP3s only. It verifies owner401/CSRF403/Origin403,
stale revision409, unsupported mode422, backup integrity/schema8, both actual
schedule modes and near-event cutover409. An interrupting scheduled item starts
599.922seconds before its preserved nominal date (600seconds target; observed
processing error≈0.078seconds). An after-end item waits for the full current
track. HLS decodes successfully and all original library hashes remain unchanged.
The real-time cold start reports not-ready before sufficient publication and
becomes ready at606.824seconds of actual HLS audio. This is not accelerated time.

`tools/delivery_player_browser_test.py` uses a separate synthetic twelve-minute
HLS fixture and the same installed HLS.js/site controller. Actual installed
Comet157.0.8103.51 plays MP3, changes to cold HLS without silent MP3 fallback,
waits for readiness, then plays near the600second delayed live position.
Observed lag599.202seconds, downloaded continuous reserve599.212seconds,
compressed cache28860089bytes under40MiB,120segments; short native media buffer
≈124.6seconds. Stop/mode changes do not auto-start a stopped player, and an
unsupported browser gets an explicit error. The page has no transport selector
or old laboratory panel and records no JavaScript errors in the successful run.

Earlier synthetic Comet runs observed an initial same-URL document navigation
with a browser-reported `other` initiator, which interrupted the test or cleared
its state. The harness now allows initial startup to settle before interaction;
the complete final run passed. The root cause of that browser navigation is not
confirmed; do not infer a guarantee of uninterrupted playback on every browser.
Native Safari/iPhone delivery/cache behavior is not certified by this desktop
test, and ten-minute offline survival is not claimed from cached duration alone.

The preparation adapter produces the actual updated private site JS exactly and
is idempotent. Only owner-selected delivery controls, schedule preview hints and
server-monitor explanations change in the admin; original audio, crossfade
parameters, station identity and passwords are not rewritten. See
[DELIVERY.md](DELIVERY.md) and [validation/delivery.json](../validation/delivery.json).

## Installed instance

The isolated test install preserves all14 old tables and45 track rows during
schema7→8 migration, including identity, credentials, broadcast state and
transition preferences. Source audio, covers/trash, other containers and the
separate public station remain unchanged. Only the requested private test-player
files change. The first preflight stopped before mutation because local/server
site hashes differed; read-only comparison found only trailing-newline changes
in app.js, and installation used the verified actual server hashes.

Installed Comet157.0.8103.51 saved HLS and restored MP3 through the visible admin
controls, with full reload persistence. The actual site automatically followed
both changes and has no laboratory/transport selector. Existing playlist rule
objects, nominal dates, library, identity, broadcast and transitions remained
unchanged. Admin widths1440/768/390/320 pass without overflow or JavaScript errors;
mobile settings and the selector-free private site were visually inspected.
The final preference isMP3. The owner's existing2second crossfade is preserved.

A small player status refresh avoids leaving the HLS-warmup text visible after
returning to MP3; the controller SHA256 is
`4c33bca5bfcee5183e0f29ea91dcb996c63fc9bf5dc95a55803e4fa62990f37d`.
This static-only update does not restart or replace the checked engine binary.
The ignored local tunnel checker previously accepted only frame-copy mode and
misreported a healthy mixed stream as unavailable. Its mode check now accepts
both documented modes; the actual tunnel check passes. No unrelated process
was stopped and no private infrastructure helper was force-added to Git.
