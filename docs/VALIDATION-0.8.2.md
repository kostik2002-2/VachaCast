# Validation — VachaCast 0.8.2, 2026-12-19

Candidate SHA-256: 5faa99bfb112ca646e8294a08d8f8f177f1225ff9ea94b3e4c77f1dd327a3d69.

- Locked offline build, cargo fmt, 74 Rust tests and Clippy passed.
- An actual rejected 320 CBR, 48 kHz stereo MP3 was accepted by the exact candidate; the stored result was verified as 320 CBR, 44.1 kHz stereo. The private source fixture is not distributed.
- HTTP tests passed for title/cover changes, stale revisions, invalid title, invalid image preserving prior metadata, upload/replacement/removal, hidden catalog, CSRF and protected folders. Metadata/cover changes preserved the stored audio SHA-256.
- Chrome against the exact binary passed actual 48 kHz upload, title save, cover upload, persistence after settings save/reopen and audio preview. Screenshots at 1440/390 pixels showed no horizontal overflow; no JavaScript errors occurred.
- The isolated station played introduction → folder song → main rotation; introductions stayed out of music history. MP3 audio and decoded HLS passed.
- The exact signed binary was installed from 0.8.1 through the host updater in that isolated station; health/version and MP3 audio passed. The working station's container identity remained unchanged.
- Compatible 44.1 kHz stereo 320 CBR MP3 introductions use the unchanged import path; the ordinary library importer retains its existing requirements. No device compatibility or bit-perfect PCM claim is made.

Private evidence: private/intro-editor-20261219. Schema 10 and runtime ABI 1 are unchanged; no production installation was requested.
