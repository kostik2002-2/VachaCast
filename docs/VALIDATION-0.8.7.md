# Validation — VachaCast 0.8.7, 2026-12-19

Tested code commit `1235b7710885c206bd5cb81aa8f2b6be0ebc7a4e`. Linux x86_64 engine SHA-256 `f7017ef0593b3bf08b8525bcc627ea63d149bf5df53a3caf7345b32d6eaa021e`.

- Locked offline musl release build succeeded. The linker reported an ignored deprecated optimization setting. Formatting, 84 Rust tests and Clippy with --all-targets and warnings denied passed. Five Node tests passed.
- The OSV batch query completed for 154 registry packages with no matching advisories after updating serde_json. This scope excludes system packages and containers.
- Isolated Docker station with synthetic signals passed import, MP3 read and HLS segment decoding. The host updater installed the signed patch from 0.8.6 with local release assets. Version and MP3 output passed after restart. The lab was stopped. No production installation.
- Chrome against the candidate preserved a second edit during each settings POST and saved it on resubmission. Transition switches, manual duration, rapid changes, conflicts, failed POST and lost acknowledgement recovery passed. Desktop and mobile widths were checked.
- Tests verify folder intro trash handling, playing-track protection and shared cover preservation. Separate temporary SQLite checks verified inventory and reversible archival, skipping recent, active, linked and shared entries. The optional source utility is described in [BACKUP.md](BACKUP.md).

## Forecast timings

Same WSL test method as [the audit](AUDIT-2026-12-19.md), main-only synthetic rotation with profiles, 10 queued tracks, one warmup, 21 samples, opt-level 3 for the engine package. Times in milliseconds for the database forecast call only.

| Tracks | 0.8.6 median | 0.8.7 median | 0.8.7 p95 |
|---:|---:|---:|---:|
| 100 | 1.546 | 1.148 | 1.699 |
| 1,000 | 9.884 | 1.111 | 1.588 |
| 5,000 | 50.497 | 3.180 | 4.251 |
| 10,000 | 100.625 | 3.600 | 5.303 |

Active scheduled folders still load their draw pools. Production latency, large scheduled pools and long-running broadcast stability were not measured.
