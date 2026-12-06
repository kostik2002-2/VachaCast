# Validation — VachaCast 0.6.2, 2026-12-06

Candidate checks completed before publication. Installation on the working station remains an explicit owner action.

## Candidate

- Linux x86-64 engine SHA-256: 139654301bd770adbbe0b362f3d9e21ca9d7d4023ae86a98ebe47e77b163f513.
- Signed update assets: release/0.6.2. Ed25519 verification with the existing release public key passed. Manifest hash matches the tested binary; schema 10 and runtime ABI 1.
- Source audio engine and public-site assets were not edited.

## Completed checks

- tools/build_wsl.py --checks --output artifacts/vachacast-engine-0.6.2: cargo fmt, 69 Rust tests, Clippy with warnings denied, offline locked release build passed.
- tools/update_status_test.py --binary artifacts/vachacast-engine-0.6.2 under WSL: actual engine HTTP service, owner login, anonymous rejection, CSRF, explicit check/apply request files, conflicting request/target rejection, previous host status compatibility, actual playlist-duration readiness, disabled/offline behavior, HTML asset versioning, installation-date persistence across process restarts and subsequent checks.
- tools/update_controls_browser_test.py in Windows Chrome: real admin templates/CSS/JavaScript with an isolated HTTP host-status fixture. Button left of broadcast control and equal button height on air/library at 1440 and 390 pixels, no horizontal overflow. Success dialog remains until its 3-second timeout, does not reappear after reload; stale completion for the previous worker version cannot announce success. Countdown advances, freezes when audio is offline/paused, and disappears after server readiness. Installed date is distinct from check time. Settings card sits on the right at desktop width, MP3 and external HLS URLs use the current origin; explicit check/install and failure states pass. No JavaScript errors.
- Eight Linux host-updater tests passed under WSL.
- The exact signed candidate was installed from 0.6.1 through an authenticated apply request in a separate Docker project using generated audio and local fixtures of the release assets. The host worker verified the signature/hash, replaced the test engine and reported complete. The new API confirmed verified_version 0.6.2, a stored installed_at and incomplete HLS accumulation. MP3 audio bytes and HLS audio decoding with FFmpeg passed. Synthetic library file hashes stayed identical. The production container ID, image and start time stayed identical; the test containers were stopped.
- Public host helper and its deployment configuration were not changed.

## Scope and limits

Browser status transitions use controlled fixtures. The local real-HTTP test uses the exact candidate binary, synthetic HLS durations and an empty isolated station. A separate Docker upgrade test uses the exact signed candidate and generated audio. This release's successful installation was exercised end to end; a forced Docker rollback of this candidate was not repeated. The unchanged host-updater failure/recovery logic is covered by its eight Linux tests. Public release download URLs are not tested while the release remains unpublished.

The installed date records the first HTTP activation of this engine version, not a reconstruction of historical installations. The timestamp is stored outside SQLite without a schema migration. The existing worker may invalidate the administration session during an update; a new login can be necessary.

Private logs, screenshots and package verification results are retained under private/update-ui-20261206. Production traffic, listener devices, iOS compatibility and long load/soak tests are outside this check.
