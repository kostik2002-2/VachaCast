# VachaCast transitions verification — 27 November 2026

Runtime source: `1a9c580`, VachaCast0.3.0 / SQLite7. Static Linux musl binary:
`2cff70effe4e8517a93c1fa7074ab2509a4511ef295f45d41a361a251c86fcbb`.

43 Rust tests pass, including preference CAS/restart, schema6→7 preservation of
every existing table, overlap deletion protection and pause/schedule forecasts.
Formatting, Clippy with warnings denied and the offline static build pass.

The real-engine integration uses disposable synthetic330/880Hz ten-second MP3s
and its own loopback Icecast. Six primary starts per mode give five consecutive
boundaries. Observed intervals:

| Setting | Expected primary interval | Observed interval range |
|---|---|---|
| 0 | Source MP3 frame duration ≈10.031s | 10.030–10.033s |
| 1 | 10−1 =9s | 8.999–9.001s |
| 2 | 10−2 =8s | 7.999–8.003s |
| 3 | 10−3 =7s | 6.999–7.002s |

Frequency detection finds both tones during each positive overlap, with no
nonfinite samples. MP3 capture and actual HLS decode pass for all four modes.
Zero-mode captured music frames match source frames exactly. Library hashes
remain unchanged in every mode. Both sides of an active overlap are protected
from deletion; an outgoing delete returns409.

A second real-stream exercise changes2→1→0→3, pauses for2seconds without
advancing the play ID, resumes, rejects a stale transition revision, runs a
scheduled interruption and an after-end schedule. The same capture connection
stays open. Scheduled items retain their full duration. Results are summarized
in [validation/transitions.json](../validation/transitions.json).

The first FFmpeg6.1 acrossfade implementation sometimes emitted empty output
for bounded one-second inputs. A prefix workaround was insufficient. The final
renderer uses standard `afade` plus `amix` with complementary linear ramps and
normalization disabled; it validates the exact overlap sample count. The
consecutive-boundary run above tests that final implementation.

Source MP3s are immutable and each play decodes them afresh. Only the live output
is encoded, never fed back into the catalog. This prevents accumulating MP3
generations; it does not make the single output encode lossless or prove that
its difference is inaudible. No subjective listening or TV/mobile-device
compatibility claim is made here. Application timing and schedule exceptions
are described in [TRANSITIONS.md](TRANSITIONS.md).

## Installation and actual Comet verification

Installed only the isolated test instance. The resource canary used two six-second
synthetic tracks with the same256MiB /0.50CPU /64PID limits, non-root/read-only/
cap-drop, its own internal network and temporary containers. Fourteen real song
starts covered3→1→2second transitions; observed primary intervals were3.000,
5.000 and4.000seconds respectively, with no engine retries or OOM. HLS decoded.

The schema6→7 migration preserved all13 old tables exactly before playback
resumed, including45 track records, owner credentials and broadcast state.
Catalog media/covers/trash, private site/config/env, other containers and the
separate public station remained unchanged. Coherent rollback backups exist.
The first install attempt was automatically rolled back because the installer
retained an obsolete schema6 assertion; that assertion was corrected before
the successful final install.

Actual installed Comet157.0.8103.51 saved1,2,3 and0 using the visible controls;
every value survived a full reload. The served settings JS matched source.
Desktop1440/768 and mobile390/320 had no horizontal overflow or JS errors; the
390px screenshot was visually inspected. Catalog, playlists, identity, broadcast
control and password remained unchanged; the final selected duration is0.
