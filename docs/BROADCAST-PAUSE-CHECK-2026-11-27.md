# Broadcast pause and right navbar — 27 November 2026

Installed only in the isolated test installation. All four links on library/Air
pages are grouped on the right in this order: Медиатека, Эфир, Открыть плеер,
Выйти. Open Player opens a separate tab with noopener. Editor navigation aligned
right. Header/action visibility and existing login/logout behavior preserved.

The former status badge is a global owner control button on both library/Air.
Green «Эфир идёт», red «Эфир на паузе»; title/accessible action hints:
«Поставить эфир на паузу» and «Продолжить эфир». Offline is separate from pause.
POST /admin/api/broadcast uses explicit desired state + revision, owner session,
Origin and CSRF. Idempotent same-state writes do not toggle again. A conflicting
revision returns409 and latest state. Buttons lock while their request is pending.
Other tabs update through their existing status polling.

## Pause semantics

Normal pause retains the current in-memory frame offset and freezes the sample
clock, queue, counters and selection. ID3-only source heartbeats maintain the
existing Icecast connection without silent audio frames, PCM or re-encoding.
HLS publishes no new audio segments while paused. Resume sends the remaining
original music frames; an overdue interrupting schedule can take precedence.
Scheduled events remain pending during pause. Health explicitly accepts owner
pause and still reports source-connected status separately.

SQLite schema5 stores paused intent and revision. Backup includes it. Restart
remains paused and starts nothing until owner resume. Exact audio-frame recovery
across process restart or source failure remains unsupported: that play ends
interrupted/failed and resume selects the next available queue/schedule item.
During uninterrupted ordinary pause/resume the same play continues.

Admin Air progress freezes, and unknown future timestamps say «После продолжения».
Its local audio pauses too and resumes only when previously playing. Other
listeners can still hear already buffered audio; global sample-exact simultaneous
silence on all clients is not promised.

## Validation

- Rust36/36, fmt --check, release --locked, JS syntax and Python compilation.
- Durable control/revision/idempotence/stale conflict/backup tests; schema4→5
  preserves legacy scheduler state/bags. Isolated offline restore rehearsal:
  old4 binary refuses5, restored4 opens, re-upgrade works. No live rollback run.
- tools/broadcast_pause_test.py used own real MP3 and independent Icecast with
  source-timeout5s. A12s pause did not end the play or advance queue/counter/HLS.
  Elapsed audio time froze; resume continued that same play/sample clock.
- An event becoming due during pause stayed pending, then played once after
  resume. Paused shutdown/restart stayed paused with no new play until resume.
-920 captured HLS music frames match original MP3 frames byte for byte; sequences
  decode with FFmpeg -xerror. All imported source files retained original bytes.
- Native browser controls: red/green state, correct tooltip and cross-page sync,
  frozen progress, no future absolute times while paused, local audio pause/
  resume, right navbar and real separate-tab opening with null opener.
  Widths1440/390/320 had no horizontal overflow.
- Full admin HTTP/import/Icecast and full playlist-browser regression suites
  passed. Scheduler/forecast ten-item real-start match/restart/date-mode suite
  passed; its1610 source music frames also decoded. The120-row pagination/sort/
  global-count suite passed with schema5.
- Comet157 on the installed test server: pause from media library, red/frozen
  state on Air, resume from Air and synchronized green state on both pages,
  both tooltips, native audio pause/resume, separate-tab player, right-aligned
  navbar and1440/390/320 layouts. Desktop/red/narrow screenshots visually checked.
  No JS errors; catalog/playlists before and after equal. Only this test's own
  control change was made and original running state restored.
- Before installation: coherent backup/rollback image; canary on copy preserved
  all old tables/settings/queue/bags/counters and introduced default running
  control. Live44 track records/media/filenames/memberships preserved. Other
  containers, public listener site and protected configuration unchanged.

No physical phone or long-duration pause/soak test. A12s laboratory keepalive
test and short deployed control test do not establish unlimited network survival.
Pause source retention can still fail if the network/source itself fails.
Clock/display estimates can differ from listeners' buffered playback.

Binary SHA256:
8a42755f87756ab501ff3c56d42de148efa7042cace57fa58463fee4f93fcab4
Runtime archive SHA256:
52437f0f958a90e6c8b572b8edff9cce6df1eb054dc71bbfb57d6dd1e4e42dc4
