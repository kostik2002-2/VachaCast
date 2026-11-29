# Owner-selected delivery and schedule compensation (0.4.0 / SQLite8)

Settings → Плеер сайта selects direct MP3 (default) or HLS with a target delay
of600seconds. This is a site player policy, not removal of the alternative stream
endpoint. The owner Air page remains a direct MP3 server monitor; its history
and forecast show actual/estimated server times and explicitly identify HLS mode.
External players choose their own buffering and cannot be forced to600seconds.

The nominal playlist `schedule_at` remains the requested Moscow listening time.
All engine due checks, interruptions, empty-event skipping, preview selection,
start validation, transition lookahead and Air forecasts derive the server due
time as `schedule_at − delay_seconds`. MP3 uses0, HLS600. No schedule row, playlist
revision, shuffle bag, interval counter or completed-event status is rewritten
by a delivery switch. Returning to MP3 removes the offset; repeated switches
never accumulate date changes. Played/skipped events are not re-armed.

After-end rules still wait for the complete current song. Interrupt rules cut
when due, except existing protection of an already playing scheduled item.
Pause can postpone a due start until resume. These cases are not guarantees of
an exact listening clock. A direct MP3 listener in HLS mode hears scheduled
items earlier than their nominal listening date; the setting explains this.

Enabling HLS is rejected with409 if it would turn a future enabled pending event
into an immediately due one. This includes empty playlists, to avoid silently
consuming their future date. Newly scheduled/re-armed dates and re-enabled
pending dates in HLS must have a future compensated server time. An unchanged
name/interval edit does not re-arm or rewrite a completed schedule. Changes
and playlist writes share the library gate and transactional validation.

`GET /api/playback` is public, read-only and no-store. It returns
`{settings:{mode,revision},delay_seconds,mp3,hls,published_hls_seconds,ready}`.
Modes are `mp3` and `hls`; delay is derived, never user-supplied. The owner-only
GET/POST `/admin/api/playback` uses session, CSRF, Origin and revision CAS.
The server window must allow at least620seconds to enable HLS. Readiness uses
the actual published manifest duration (600seconds plus one complete segment),
not the configured maximum. SQLite7→8 adds only default `delivery_settings`;
database exports include policy without changing old tables or credentials.

The private test-site player loads `tools/stream-playback.js`; the old laboratory
selector is not loaded. It reads policy before choosing audio and polls for
changes. An active player resets its old transport on a mode change; stopped
players remain stopped. MP3 and HLS URLs remain available for external clients.
HLS.js uses an explicit600second live sync target, startPosition−1, no automatic
speed-up, a short MSE buffer and the existing bounded40MiB compressed cache.
The gallery uses the same audio timeline metadata rather than live server song
names. Policy failures and unsupported HLS do not silently fall back to MP3,
which would defeat schedule compensation.

After a fresh engine/HLS session starts, the site waits until enough real audio
has been published. There is no invented audio or future renderer. Thus the
first cold HLS start can require about ten minutes. Once warm, clients load the
published past audio and start at the delayed live position. HTTP delivery,
segment boundaries, pauses, browser buffering and recovery affect exact delay;
this is compensation of a target, not universal wall-clock synchronization.
The native HLS fallback attempts a delayed seek and reports inability to obtain
that position; Safari/iPhone buffering and metadata are not certified by desktop
Chromium tests. A ten-minute server window alone never proves an offline reserve.

Only the isolated test site's requested player files change. The separate live
station, public domain/site, library audio, cover art, credentials and unrelated
services are outside this change. The original program and immutable media are
not re-encoded merely by choosing a delivery mode.
