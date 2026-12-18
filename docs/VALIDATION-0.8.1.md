# Validation — VachaCast 0.8.1, 2026-12-18

Candidate SHA-256: 1ad14aa715088b79fa528533988bb4b55672957100a043df750d0076d9db4095.

- Offline locked build, cargo fmt, 74 Rust tests and Clippy passed.
- The exact signed binary was installed from 0.8.0 in the isolated generated-audio station through its host updater; health/version and MP3 audio passed. The working station was not updated.
- Chrome against that binary: create dialog contains no checkbox; real create request contains only the name; folder creation succeeds; edit toggle reads «Выделить» with the original description; the enabled gain persists after save and reopen. Checked at 1440 and 390 pixels without horizontal overflow or JavaScript errors.
- Only admin HTML/JavaScript and package version were changed; Rust audio/scheduling sources are unchanged from 0.8.0. No new audio-processing behavior or device compatibility is claimed.

Private evidence: private/ui081-20261218. Existing installed folders and gain settings retain their values.
