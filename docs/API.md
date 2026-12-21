# HTTP API v1 — prototype contract

The public playback endpoints below are GET/HEAD, same origin as the private test site. API responses
are JSON (`application/json`), `Cache-Control: no-store`, and
`X-Content-Type-Options: nosniff`. No wildcard CORS. The playback API is read-only.
Optional authenticated administration and upload routes are documented in
[ADMIN.md](ADMIN.md); they are disabled without an owner password.

| Route | Response |
|---|---|
| `/api/nowplaying` | Current state, actual history, planned queue, transport status |
| `/api/nowplaying/{station}` | Same response; compatibility alias for the existing site |
| `/api/history` | `{schema_version:1, items:[Play, …]}`, newest first, at most 10 |
| `/api/upcoming` | `{schema_version:1, items:[PlannedPlay, …]}`, earliest first, at most 10 |
| `/future.json` | Array of the same PlannedPlay objects, compatibility alias |
| `/api/listeners` | Recent active MP3 + HLS audio clients (90-second window) |
| `/api/status` | `{schema_version:1, is_online, stream, error}` |
| `/healthz` | HTTP 200 when source sends frames and HLS has a recent segment; otherwise 503 |
| `/listen/vachacast/radio.mp3` | Streaming HTTP MP3 proxy to this installation's Icecast |
| `/hls/live.m3u8` | Live HLS media playlist, timestamped Packed Audio MP3 segments |
| `/covers/<id>.webp` | Generated optimized artwork |
| `/api/station/{station}/art/<id>.webp` | Compatible artwork route; numeric station `1` is also an alias |

The schema is [config/api.schema.json](../config/api.schema.json). Route-specific
definitions are `$defs.Nowplaying`, `History`, `Upcoming`, `Listeners`, `Status`.
Unknown extra fields are allowed for forward compatibility. Breaking changes
require another `schema_version`.

`played_at`, `ended_at`, `server_time` and health timestamps are Unix seconds
since 1970-01-01T00:00:00Z, with fractional precision. They do not depend on a
display timezone. All durations, elapsed/remaining and HLS-window values are
seconds, not milliseconds. Clients should use `server_time` to estimate clock
offset. `song.id` is a content fingerprint, while a future row's `id` is the
persisted queue reservation sequence; repeated songs can have distinct plays.

`Song` contains `id`, `artist`, `title`, `album`, `art`, and `text`.
Artwork uses a relative `/covers/…` URL. The former station-specific routes remain
aliases to the same cover directory. Android TV acceptance on a real device has
not been repeated for this release; route compatibility alone does not certify it.

`now_playing` is null when no track is playing. Otherwise it contains `song`,
`played_at`, source-frame `duration`, computed `elapsed`, `remaining`, and
`playlist:"Music"`. A transport failure can temporarily leave last known data;
clients must respect `is_online`. `error` is null or a diagnostic string, never
a success indicator. Database/state failures return 503 with
`{"error":"state_unavailable"}`. An empty library is a supported offline state:
the HTTP server remains available, the audio supervisor retries, health is 503.

History contains only completed, failed or interrupted actual play attempts;
it is not synthesized from a forecast. `duration` in a history entry is actual
attempt duration, `ended_at - played_at`; source duration remains on the track.
After a process restart an unfinished attempt becomes `interrupted`.

Future entries include `estimated:true` and planned duration. GET never runs
the random selector or changes a queue reservation. Entries persist in SQLite
and advance on actual playback. A file failure removes invalid reservations;
future times can then change. They are forecasts, not prepublished future audio.
An initially offline forecast anchors to response time and must not be treated
as a scheduled, committed broadcast.

Public music galleries should exclude jingles; the owner monitor includes them. Arrays
may have fewer than 10 entries during warm-up or with an empty library. The
approved site's current five-card gallery deduplicates song IDs and shows two
on either side; API capacity for 10+1+10 does not imply a 21-card interface.

Since 0.6.0, `listeners.current` and `total_all_transports` are the same estimate
of active MP3 + HLS clients: salted IP/user-agent identities with successful audio
delivery in the last `active_window_seconds` (90 seconds). `measurement` is
`active_audio_clients`; `capacity_limited` reports saturation of the bounded
10,000-identity map. The response has no per-transport subtotal. Closing a player
can take up to 90 seconds to disappear. Clients behind the same NAT with the
same user agent can merge; buffered offline listening is not observable. These
are not unique people or guaranteed audible sessions. Audio probes can count;
owner-monitor requests are excluded. The prior `icecast_connections` measurement
represented different semantics and must not be interpreted as the new total.

The HLS test mode carries song metadata in ID3 PRIV events using sample-based
offsets. The test client selects the track and elapsed time from the media clock,
retains bounded cue positions when the manifest slides and caches artwork.
The Comet verification is documented in COMET-VALIDATION.md. Native Safari's
buffer policy is not controlled or guaranteed by this API.

## Owner broadcast monitor

`GET /admin/api/air` requires an owner session; it is disabled when administration
is disabled. `/admin/air` and `/admin/air/` serve the login/monitor page.
The navbar links the media library, track editor and broadcast monitor.

Use `GET /admin/api/air?mode=mp3` or `?mode=hls` for the local monitor selection.
HLS without active playback selects the published audio edge minus the configured
600-second delay; when the delayed window is incomplete, `monitor.ready` is false.
The MSE player supplies its ID3 `play_id` and `elapsed` to follow heard audio.
The optional pair must be positive ID and finite elapsed in 0..86400 seconds.
`monitor` exposes mode, ready, audio_position and clock_advancing. Polling and
returning to the tab update metadata even without Play. Native HLS uses the
server preview when audio cues are unavailable.

Response: `{server_time,is_online,current,history,upcoming,monitor}`. History contains
at most ten actual ended plays, newest first, including interval and scheduled
insertions. The currently playing entry is separate. Upcoming contains at most
ten combined planned entries in playback order, including additional playlists.

An entry contains `{play_id,track,playlist:{id,name},reason,started_at,ended_at,
expected_end,status,estimated,will_interrupt}`. Track has the same safe metadata
fields as the owner catalog, without a disk path. `reason` is main/interval/
scheduled. Actual history has ended_at and no expected_end; future/current
entries expose an estimated expected_end. Future play_id is null. `will_interrupt`
marks a planned truncation due to a scheduled interrupt. All times are Unix
seconds; this page explicitly formats Europe/Moscow. Deleted playlist history
retains its original ID and displays a deleted-playlist label.

The authenticated forecast reads one metadata snapshot, simulates rules in
memory and writes no queue, bag, schedule, counter or history records. Random
selection uses the same saved bag and reproducible seeded draw as the engine;
reading or repeatedly polling cannot change the selected ID. Older bag JSON is
compatible (missing draw counter defaults to 0); SQLite stays schema 4. Main
entries come from the existing persisted queue, not a newly sampled fake list.
If there are fewer real planned entries (empty/offline/newly changed library),
the list is shorter. A future one-shot can follow a gap if no main queue exists.

Forecast times and ordering assume the current library/settings and successful
playback. File failures, edits, actual frame-boundary timing and clock changes
can change them. The MP3 player has independent listener buffering; it does not
claim that a displayed server transition is already audible locally. Native
playback requires a user action and survives metadata/list refreshes.

Polling is 2 s when visible and 10 s in a hidden page, with an 8 s request timeout and no
overlapping requests. Failed refreshes retain prior data with an explicit
warning. Session expiry hides private content and stops/removes audio source.
This endpoint does not add queue editing or reordering. Public `/api/upcoming`
and compatibility snapshots retain their existing main-queue-only estimates.

The Air and media library headings contain the global broadcast control button.
Open Player and Log Out are in their top navbar, visible only to an authenticated
owner. Air refreshes automatically; no manual refresh button is shown. Log Out
uses the session CSRF token and stops/removes the Air audio source.


## Global broadcast pause (schema5)

`GET /admin/api/broadcast` requires an owner session and returns
`{broadcast:{paused,revision}}`. POST to the same URL takes
`{paused:boolean,revision:integer}` and requires owner session, same Origin and
CSRF. Desired-state writes are idempotent; an outdated revision changing state
returns409 with the latest broadcast object. The same button on library/Air
pages controls the same server state. Public status and owner Air snapshots
include broadcast. Green: «Эфир идёт», red: «Эфир на паузе»; native title hints
«Поставить эфир на паузу» / «Продолжить эфир». Offline remains a distinct state.

A normal pause freezes the sample clock and saved in-memory frame position,
queue, counter and random/scheduled selection. Existing Icecast source is kept
alive with ID3-only heartbeats; no music, silence audio frames, PCM processing
or re-encoding is inserted. HLS gets no new audio segments during pause.
`healthz` treats intentional pause as healthy and exposes paused separately.
Its source_connected value still reports the actual source-session state.

The control flag and revision persist in SQLite schema5. On restart the station
stays paused. Exact frame-position recovery across restart/source failure is
not implemented: such a session ends interrupted, and an explicit resume starts
the next available queued/scheduled item. During an uninterrupted process,
resume continues the same track, unless an overdue interrupting event takes
priority. New/overdue scheduled events wait while paused, then follow existing
interrupt/after-current rules once resumed. No song completes just from wall
clock time spent paused.

Air current_elapsed/current_remaining are audio-time estimates excluding pauses.
UI progress freezes while paused. Future timestamps are hidden with «После
продолжения», since the resume time is unknown. Listener buffers can still play
already delivered audio after server pause. The admin Air player is also paused
locally; it resumes only if it was playing before the server pause. No promise
of instantaneous silence on every listening device is made.

The top navbar groups Media Library, Air, Open Player and Log Out on the right;
Open Player keeps target=_blank and rel=noopener.

## VachaCast general settings (schema6)

Owner pages `/admin/settings` and `/admin/about` share the administration session. Settings, password rotation, database download, storage and About endpoints are specified in [SETTINGS.md](SETTINGS.md). Nowplaying adds an optional `station` object with `name`, `description` and fixed `timezone: Europe/Moscow`; legacy endpoint names and all audio URLs remain compatible.


## Audio options (schema 10)

Playlist creation and playlist settings accept an optional boolean `jingle`. New folders default to false. Omitting it on edit preserves the saved gain flag. Playlist settings return the current boolean. It adds 1.5 dB before limiting when the playlist is the playback origin.

`GET /admin/api/transitions` requires an owner session and returns
`{settings:{seconds,smart,revision},active_seconds,active_smart,mode,pending}`.
`POST` requires the same session, CSRF token and same-origin rules as other owner
writes; body `{seconds:0|1|2|3,smart?:boolean,revision}`. A stale revision returns409, invalid
range400, unavailable FFmpeg mixing support503. Successful writes return the
saved settings and a message. Settings persist independently of station identity.
When smart is true, seconds is retained for manual mode. Omitting smart selects manual mode. The public stream field `smart_transitions` indicates the active choice. The additive public stream fields describe requested and active transitions;
`mode` is either `mp3_frame_copy` or `pcm_crossfade_mp3`.
See [TRANSITIONS.md](TRANSITIONS.md) for timing and encoding limitations.

## Delivery policy and nominal schedule time (schema8)

See [DELIVERY.md](DELIVERY.md): owner-selected direct MP3 or HLS with a600second
target delay, public read-only player policy, preserved nominal schedule dates,
compensated server starts and safe cutover validation.
