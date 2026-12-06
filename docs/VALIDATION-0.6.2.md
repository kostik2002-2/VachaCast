# Validation — VachaCast 0.6.2, 2026-12-06

Prepared locally; not published or installed on the working station.

## Candidate

- Linux x86-64 engine SHA-256: 139654301bd770adbbe0b362f3d9e21ca9d7d4023ae86a98ebe47e77b163f513.
- Signed update assets: release/0.6.2. Ed25519 verification with the existing release public key passed. Manifest hash matches the tested binary; schema 10 and runtime ABI 1.
- Source audio engine and public-site assets were not edited.

## Completed checks

- tools/build_wsl.py --checks --output artifacts/vachacast-engine-0.6.2: cargo fmt, 69 Rust tests, Clippy with warnings denied, offline locked release build passed.
- tools/update_status_test.py --binary artifacts/vachacast-engine-0.6.2 under WSL: actual engine HTTP service, owner login, anonymous rejection, CSRF, explicit check/apply request files, conflicting request/target rejection, previous host status compatibility, actual playlist-duration readiness, disabled/offline behavior, HTML asset versioning, installation-date persistence across process restarts and subsequent checks.
- tools/update_controls_browser_test.py in Windows Chrome: real admin templates/CSS/JavaScript with an isolated HTTP host-status fixture. Button left of broadcast control and equal button height on air/library at 1440 and 390 pixels, no horizontal overflow. Success dialog remains until its 3-second timeout, does not reappear after reload; stale completion for the previous worker version cannot announce success. Countdown advances, freezes when audio is offline/paused, and disappears after server readiness. Installed date is distinct from check time. Settings card sits on the right at desktop width, MP3 and external HLS URLs use the current origin; explicit check/install and failure states pass. No JavaScript errors.
- Public host helper and its deployment configuration were not changed.

## Scope and limits

Browser status transitions use controlled fixtures. The real-HTTP test uses the exact candidate binary, synthetic HLS durations and an empty isolated station; it does not pretend to be a complete signed Docker replacement or a real-audio upgrade test. A full host-updater installation/rollback run with this signed candidate and real audio is still required before public release.

The installed date records the first HTTP activation of this engine version, not a reconstruction of historical installations. The timestamp is stored outside SQLite without a schema migration. The existing worker may invalidate the administration session during an update; a new login can be necessary.

Private logs, screenshots and package verification results are retained under private/update-ui-20261206. Production traffic, listener devices, iOS compatibility and long load/soak tests are outside this check.
