# HLS site stop preserves covers — 28 November 2026

Source checkpoint 1db33a0. No Rust binary, database schema or audio algorithm change.

Cause: the site Stop action destroyed the HLS transport and reset media time while
the metadata layer revoked all blob artwork URLs and cleared its timeline. The
next gallery refresh therefore rendered pending metadata and blank artwork.

The metadata view now captures the last complete timeline presentation before
transport destruction. Intentional Stop retains that presentation and the existing
bounded 8 MiB artwork cache. Audio, media source and compressed segment prefetch
still stop. Reconnecting keeps the previous gallery until actual fresh timeline
cues are available. Explicit disposal/pagehide and policy resets release metadata
and blob URLs. Script references have content fingerprints to update browser
caches; the site-preparation helper applies the same fingerprints on future copies.

Validation:
- Existing Node ID3/UTF-8/cue/progress/backwards-seek checks and JavaScript syntax pass.
  Python browser fixture and preparation helper compile.
- Existing Comet 157.0.8103.51 transport fixture passes MP3 audio, cold-HLS wait,
  ready-HLS audio, compressed reserve, no silent MP3 fallback, stopped policy
  changes without autoplay and unsupported-browser error. Observed HLS lag
  598.98 seconds with the unchanged 600-second setting.
- New disposable fixture serves the actual site and synthetic audio/timeline/
  colored covers. Its real site button preserves all five decoded covers in both
  MP3 and HLS after Stop. HLS title/progress remain visible across a full metadata
  poll interval; audio and prefetch stop. Restart and seeking update metadata for
  fresh cues; repeated stops, offline refresh and explicit URL disposal pass.
  Widths 1440/390 are exercised. The harness was adjusted for the site's existing
  startup autoplay and waited for the startup overlay before interacting.
- Only index.html, js/playback-view.js and js/stream-playback.js changed in the
  isolated test installation. Previous site files and a verified SQLite backup
  are retained privately. Engine/other container start times, binary, configuration
  and every other site file remain unchanged. No services restarted.
  MP3 retrieval reads 32768 bytes; separate public station remains unchanged.
- Installed-site Comet validation plays actual ready HLS, presses the site button,
  checks unchanged gallery/title/progress after 6.5 seconds, then restarts audio.
  Desktop/mobile widths, served script hashes, content-versioned URLs and unchanged
  owner playback policy pass. No JavaScript errors. The mobile paused screenshot
  was visually inspected.

This preserves the last delayed HLS presentation while listening is stopped; it
does not present server-live metadata as though it were the delayed audio.
Native Safari/iPhone behavior was not independently exercised in this check.
No public push or public station switch.
