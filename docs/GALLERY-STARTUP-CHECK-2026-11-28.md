# Complete HLS gallery and startup readiness — 28 November 2026

Runtime source 5ad0ca4; schema 10 unchanged.
Static binary SHA-256:
33c8a6a5370cb771f3ffd1b13c69f093155d3f0a627f2c6c3f195fa71a9cd8d6

The in-browser HLS window could lack the two preceding songs. Initial rendering
could also commit pending HLS metadata or server-live MP3 metadata before policy
loading completed. The splash therefore did not reliably mean the delayed gallery
was ready.

GET /api/playback/gallery?play_id=N now supplies actual previous/subsequent
recorded plays anchored to that play. The default endpoint selects the delayed
preview from persisted history using the configured delay; before that history
exists it uses the latest actual play. It does not invent unavailable neighbors.
Rows include play_id, song, played_at, duration and playlist. Private audio paths
are excluded. The endpoint is read-only/no-store, bounds neighbor scans, returns
400 for invalid IDs, 404 for unknown plays and 503 for unavailable state.

The site waits for playback policy and complete gallery context before first
render. The splash waits for decoding all five images and their reflections.
Initial image requests have a 15-second deadline; unavailable artwork retains the
existing decoded station fallback, while unavailable initial metadata shows Retry.
On playback, the current song/time still comes from in-band HLS cues; only its
neighbor context comes from the matching actual play ID. Visible artwork paths
are protected from eviction in the bounded 12 MiB image cache. Stop retains the
whole presentation; reconnect replaces it only when fresh context is available.
The private site adapter and preparation helper reproduce the app changes.
The modified app, playback-view and stream controller have content-versioned URLs.

Checks completed:
- 54 Rust tests pass, warnings-denied Clippy and musl release pass. The new DB test
  finds an old play beyond the most recent ten entries and checks both neighbors
  without modifying history.
- Disposable HTTP test checks explicit/default delayed anchors, missing/malformed
  IDs, no private paths and unchanged play records.
- Existing Node ID3/cue/progress tests and JS/Python syntax pass.
- Real Comet 157.0.8103.51 site fixture checks five covers after Stop in MP3 and
  HLS, retained side cards, title and progress, restart, subsequent cue updates,
  offline refresh and explicit cleanup. A cold HLS load with deliberately delayed
  artwork retains the splash, then shows all five decoded images. Initial API
  failure exposes Retry and recovery succeeds. No JavaScript errors.
- Existing Comet transport fixture still plays HLS with approximately 599-second
  delay for the unchanged 600-second setting and passes policy/stop/MP3 checks.
- Only the isolated test engine/site were updated. Verified coherent backups
  and prior image are retained privately. Existing table rows, 69 track records
  (including tombstones), credentials, settings, memberships and broadcast intent
  survive. MP3 retrieval reads 32768 bytes; five-second HLS decoding passes.
  Public station, other containers, media, covers and trash are unchanged.
- Installed Comet records the exact first is-ready transition: five decoded
  nonblank images are present at that transition. Stopping preserves previous,
  current and subsequent cards over 6.5 seconds. Both old-play API neighbors,
  script hashes, cache-version URLs, unchanged owner playback policy and
  widths 1440/390 pass. The mobile screenshot was visually inspected.

The initial deployment preflight correctly refused a Windows CRLF versus Linux
LF hash mismatch before changing server files. Preconditions were reconstructed
from the preserved original local copy and checked against the preceding verified
deployment; text assets were normalized before the successful installation.
A test harness was corrected to accept Axum's plain-text malformed-query response.

The test-engine restart resets its published HLS window. Full delayed listening
needs roughly ten minutes of fresh audio; the gallery loads immediately from
history during that warm-up. Native Safari/iPhone was not independently tested.
No public push or public station switch.
