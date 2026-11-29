# Global audio transitions (0.3.0 / SQLite7)

Settings → Эфир и переходы offers 0, 1, 2 or 3 seconds and an explicit Save.
Default0 keeps the existing music-frame-copy route. Positive settings use
FFmpeg decoding, linear complementary fades (`afade`/`amix`, `tri`) and one continuous
libmp3lame320kbps stereo44.1kHz output encoder. Both Icecast MP3 and HLS receive
that same encoded output. The renderer always reads immutable catalog MP3s;
its PCM/output is never imported or saved back, so repeated broadcasts do not
create successive lossy generations. Mixing still requires one lossy output
encode; this is not lossless PCM, a measured audibility guarantee or sample-gapless.

Changes apply at song boundaries without reconnecting Icecast or restarting
the station. Changing a positive duration affects the next prepared boundary.
Entering positive mode from0 starts the next song in the new encoder; the first
actual overlap follows that song. Returning to0 finishes the current rendered
song and flushes the encoder before the next song returns to frame copy.
Encoder delay/padding and MP3 frame timing remain; no silent gap is deliberately
inserted. Metadata switches to the incoming primary song at the overlap start.
The outgoing track remains protected from deletion until its tail is sent.

For very short files overlap is capped at half of each song's actual available
length. A one-track playlist may legitimately repeat the same ID. Existing
interval and ID-based shuffle rules still select the incoming song. Scheduled
items keep hard boundaries before and after their playback: after-end events
wait for the full previous song, interrupt events cut at their due time, and
scheduled clips are not shortened by ordinary overlaps. Pause freezes output
and advancement; lookahead does not consume queue/bag entries while paused.
Future Air times account for normal overlaps and these schedule exceptions.

## Implementation decision

Keep the existing FFmpeg dependency rather than add a mixer service or hand-write
DSP. Rust supervises bounded PCM buffers (at most3sec outgoing tail and6sec
incoming probe), temporary overlap files, bounded encoded-frame channels, process
lifetimes and the shared paced MP3/HLS clock. No gain/limiter or original rewrite.
The standard `afade` and `amix` filters avoid an FFmpeg6.1 `acrossfade` EOF
edge case with bounded one-second inputs. Mixing has normalization disabled,
complementary linear gains and exact sample-count validation. Temporary files are removed on success or
failure. Runtime failures are reported and use the existing engine retry path.

SQLite6→7 adds only `audio_settings(singleton,transition_seconds,revision)` with
initial0/revision0. Existing tables, credentials and playlist memberships are
preserved. Backups include the new table. Owner changes use revision CAS,
session/CSRF/Origin guards, and check FFmpeg afade/amix/libmp3lame availability.

## Verification

`tools/transitions_integration_test.py` creates only disposable synthetic audio,
separate loopback ports, an Icecast and a real engine. It checks two real song
boundaries, detects both source tones in the overlap, decodes actual MP3/HLS,
checks zero-mode source frame identity and immutable originals, and rejects
outgoing deletion. `--controls --seconds 2` also exercises live setting changes,
pause/resume, stale revisions and both schedule modes. Private captures and
infrastructure reports remain outside Git. No separate public station is changed.
