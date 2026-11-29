# Local Air MP3/HLS monitor — 28 November 2026

Runtime source 82509d3; version 0.5.0; schema 10 unchanged.
Binary SHA-256:
198f2c99f2c8d8990aef494d3aebfc67d9234173ceabb804e92a1d65fa5c57b7

Added the switch at the right of the gray audio-control bar. On narrow screens
it stays right-aligned on the second row inside the same gray area. Choice is
local storage only; a new browser defaults to MP3. The server timeline lists
and current card are not changed to the delayed monitor timeline.

New authenticated, read-only monitor-policy and HLS manifest/segment routes use
only fixed, validated file names under this station's HLS directory. They do not
change the public delivery setting, scheduler or broadcast control. Private monitor
audio requests are excluded from the public listener estimator. Embedded hls.js
1.6.19 and its Apache-2.0 license are shipped without CDN dependencies; the license
is also retained in runtime documentation. CSP adds media-src blob: for MSE;
script-src remains self and the worker is disabled for this monitor.

Validation:
- 55 Rust tests pass, including the protected segment-name whitelist. Offline
  Clippy with warnings denied and the musl release build pass. JavaScript/Python
  syntax passes. A draft test-module placement was fixed before the clean build.
- Disposable Rust station, synthetic MP3 upstream and prerecorded synthetic HLS
  archive use separate random loopback ports and temporary data. Actual installed
  Comet 157.0.8103.51 plays both protected audio transports. HLS lag measured
  599.98 seconds for the fixed 600-second monitor target.
- With the global policy still MP3, the local switch resumes active listening
  in HLS then MP3. Paused switches stay paused, reload retains the browser choice,
  and a second browser still defaults to MP3. A cold-HLS response shows a local
  waiting message and recovers; rapid changes cancel stale HLS setup.
- Station settings, delivery settings/revision, broadcast state and listener
  totals/current estimate remain unchanged; no station-write requests are sent.
  Anonymous policy/manifest/segment requests return 401. Logout stops the player
  and closes access. A harness selector was corrected to Air's actual login panel.
- Desktop placement is checked against bar geometry; widths 1440/768/390/320
  have no horizontal overflow. Desktop and mobile gray-bar images were visually
  inspected. No JavaScript or CSP errors.
- Installed only in the isolated test project with coherent verified backups and
  the old image retained privately. All 17 existing tables and their rows survive
  the offline check before resume; 69 existing track rows include tombstones.
  Settings, credentials, catalog, memberships, broadcast intent/revision, public
  site, media/covers/trash and unrelated containers remain unchanged. MP3 retrieval
  reads 32768 bytes and FFmpeg HLS decoding passes for five seconds.
- Installed-site Comet confirms actual protected MP3 playback, right-side switch,
  ready/waiting HLS status, paused switching, unchanged station settings, zero
  station-write requests, excluded monitor listener count and logout protection.
  Served asset hashes and widths 1440/390/320 pass; no JavaScript/CSP errors.

The one-time binary installation restarts the test engine and its HLS window
needs roughly ten minutes to refill. Ordinary local MP3/HLS switching does not
restart the engine or change the broadcast. Native Safari/iPhone was not
independently exercised. No public push or public station switch.
