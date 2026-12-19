# VachaCast 0.8.8 checks

- Locked build, formatting, 84 Rust tests and Clippy passed.
- Isolated Docker lab with synthetic audio, private TLS and the metadata service. MP3 and HLS checked.
- Chrome at 1440 and 390 CSS pixels. Installed via Settings, verified immediate switch, placement, filename-based metadata and cover on a synthetic upload, disabled and reloaded.
- Reopened the same lab data with 0.8.7, applied signed 0.8.8 via the updater, confirmed audio, installed package and disabled switch.

This exercises retention across the tested binary replacement only. Background lookups are best effort and pending jobs do not survive restart.
