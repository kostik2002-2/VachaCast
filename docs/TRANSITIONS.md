# Broadcast audio (0.7.0)

Settings → Эфир и переходы lets the owner select a fixed duration (0–3 seconds) or Умные переходы. Save applies the preference at the next available boundary. Smart mode retains the manual value. It overlaps only quiet edges of both tracks, up to three seconds, using momentary loudness relative to the programme. Strong attacks and missing analysis get a clean cut. This is an energy heuristic with no speech classifier.

A single low-priority worker scans new uploads and the existing catalog. It stores loudness, range, bass and treble corrections, cue points and quiet-edge lengths by track ID and audio hash. Failed scans retry after one hour. During analysis the output uses a fixed level adjustment and the master limiter. The next play uses the completed profile.

Long edge silence below −60 dB is shortened with 80/120 ms margins. Abrupt edges can receive 40/60 ms padding. Internal pauses stay intact. The decoder applies bounded equalization, three-band compression and gain per track. The Джинглы switch on an extra playlist adds 1.5 dB before limiting and leaves scheduling and selection alone. Actual gain depends on peak limiting.

All durations including zero use a continuous MP3 320 kbps stereo 44.1 kHz encoder shared by Icecast and HLS. Source MP3 files stay intact. Each broadcast involves a lossy encode. A missing filter or encoder at session startup triggers a logged frame-copy fallback. Metadata switches at the overlap start.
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
lifetimes and the shared paced MP3/HLS clock. The shared limiter runs at four times the output sample rate.
The standard `afade` and `amix` filters avoid an FFmpeg6.1 `acrossfade` EOF
edge case with bounded one-second inputs. Mixing has normalization disabled,
complementary linear gains and exact sample-count validation. Temporary files are removed on success or
failure. Runtime failures are reported and use the existing engine retry path.

SQLite schema 10 gains three auxiliary tables: `audio_profiles`, `smart_transitions` and `jingle_folders`. Existing revision checks and owner session protections apply. Manual seconds and the smart flag are saved atomically.

## Verification

`tools/transitions_integration_test.py` creates only disposable synthetic audio,
separate loopback ports, an Icecast and a real engine. It checks two real song
boundaries, detects both source tones in the overlap, decodes actual MP3/HLS,
checks zero-mode separation and immutable originals, and rejects
outgoing deletion. `--controls --seconds 2` also exercises live setting changes,
pause/resume, stale revisions and both schedule modes. `--smart --seconds 0` checks cue trimming and adaptive overlap on generated fades. Private captures and
infrastructure reports remain outside Git. No separate public station is changed.
