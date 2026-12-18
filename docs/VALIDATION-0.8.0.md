# Validation — VachaCast 0.8.0, 2026-12-18

Candidate SHA-256: e53f3730481c15419c916f7a833b3bf45e3ebd02961e2530883a419d7593be79.

- Offline locked Linux x86-64 build: cargo fmt, 74 Rust tests and Clippy with warnings denied passed.
- New unit coverage: hidden introductions stay outside visible library totals; one song is reserved at introduction start; that reservation survives reopening the database; forecasts include introduction duration and do not duplicate it during an active pair; the introduction is excluded from history; the permanent folder cannot be removed or renamed; an existing «Джинглы» folder is adopted idempotently with its existing ID, revision and schedule.
- An isolated Docker project with generated audio exercised actual HTTP login/CSRF, upload, preview, replacement, removal, invalid upload preserving the old attachment, rejection for main/system folders, protected-folder deletion, and the real scheduled sequence introduction → folder song → main rotation. MP3 audio bytes and HLS audio decoding passed. The working station's container identity remained unchanged.
- Windows Chrome against that actual candidate: upload and audio preview, subsequent settings save, persistence after reopening, deletion, protected system-folder UI, desktop 1440 px and mobile 390 px, no horizontal overflow or JavaScript errors.
- The exact signed package was exercised through the host updater from 0.7.0 in the isolated station. The old engine reopened the additive tables; the upgrade completed with working audio. The test containers were stopped.
- Public package assets are verified again on publication. Installation on the working station is left to its owner.

Scope: synthetic audio and Chrome are tested. Native iOS/Android, prolonged traffic and a forced Docker rollback of this candidate are not claimed. Existing host recovery behavior is unchanged. A missing or unreadable introduction is skipped at selection so the song can proceed; normal safe transitions protect the pair. A service restart during the introduction resumes the reserved song, rather than replaying the introduction.

The extension retains schema 10 and runtime ABI 1, adding separate tables for system-folder identity, hidden introductions and the reservation. Existing playlists, schedules and main rotation are preserved. Historical service rows are retained for play-reference integrity; replaced/deleted introduction audio files are removed.

Operational evidence and screenshots are retained under private/folder-intros-20261218; no station audio, credentials or private infrastructure are included in source or release files.
