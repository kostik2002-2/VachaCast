# Transition generation experiment —27November2026

This is an offline FFmpeg prototype and a repeatable test harness, not an
installed station mixer. The existing Rust copy transport, station runtime,
scheduler, HLS, admin, files and database were not changed or restarted.
No subjective listening verdict or percentage quality estimate is claimed.

Two owner-provided real MP3 library files were copied read-only over the existing
owner SSH connection into ignored private storage. Source SHA256s were checked
against transfer and after rendering. Server hashes of every library MP3 and
stable metadata/settings/credential/broadcast tables matched before/after;
engine StartedAt was unchanged. Source paths/metadata/music remain private.

Each source contributes a12-second excerpt starting at30seconds. Both are
decoded as stereo44.1kHz floating-point PCM. A2-second linear-amplitude (tri/tri)
crossfade is rendered with FFmpeg/libmp3lame320k CBR, one output encoding. The
reference is the same decoded/trimmed/mixed PCM before this extra MP3 encoding,
not the original lossless recording master. Fixed common headroom would be
applied to both branches if needed; for these excerpts measured gain was1.0,
so no attenuation was needed. There is no limiter or loudness normalization.

Ten fresh renders reopened the same original MP3 copies. All ten complete MP3
SHA256s matched; all ten decoded PCM hashes matched too. Each yielded970200
samples/channel (22seconds). The laboratory renderer rejects a rendered MP3 as
a source, and source files stayed unchanged. This proves absence of additional
encoding generations in this measured fresh-source route. It does not prove
future station integration correct until that integration is tested.

A separate negative control fed each encoded output into the next encoding,
reaching10 output generations. Its PCM and MP3 hashes differed from the first
output. Numerically, crossfade-reference SNR was32.294dB for the first output
and26.079dB at the10th chained generation. These are calculated as
10log10(mean(reference^2)/mean((reference-decoded)^2)), using aligned equal-length
floating PCM samples. They are signal-error measurements, not percentages of
sound quality or proof of audible/inaudible differences. Single extra-encoding
comparisons on the two unchanged excerpts measured31.998dB and43.019dB.

Additional0.5s and4s crossfades yielded23.5s and20s, decoded without FFmpeg errors
and with finite sample peaks below1 in these fixtures. Nine private audition
assets include before/after WAV comparisons, PCM/MP3 crossfade comparison, both
fade durations and the intentionally wrong10-generation example. The WAVs are
32-bit float so audition does not add another MP3 generation to A/B.

Installed Windows Comet157.0.8103.51 played all9 assets with advancing clocks and
no decoder/JS errors; the page pauses other examples when another starts.
1440/390/320px layouts had no horizontal overflow and no external requests.
Two early browser passes lost execution context; a diagnostic retry completed
all9, while observing one same-file navigation. The cause of that local-file
navigation is unconfirmed; no claim of uninterrupted local-file playback.
This was a muted automated decode/playback check, not a human listening test.

Run Open-VachaCast-Transition-Test.cmd in the project root to open the successful
private audition in Comet. tools/open_transition_test.py validates the private
latest pointer and path. Tests/docs/launcher are source; music, reports with
source metadata and audition files remain ignored. No public publication.

[Measured results](validation/transition-generations.json).
Primary processing reference: https://ffmpeg.org/ffmpeg-filters.html#acrossfade .
Version measured: ffmpeg version N-122480-gcc8f392136-20260118 Copyright (c) 2000-2026 the FFmpeg developers.
