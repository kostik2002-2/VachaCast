# Validation — VachaCast 0.8.3, 2026-12-19

Candidate SHA-256: 5d30a6d4133f686af47fa6ad1afc84bf92a603a083be823e6b935e002a9b85a2.

- Locked offline build, cargo fmt, 76 Rust tests and Clippy passed.
- New persistence test verifies enabled default, revision conflicts, retained transition preferences, disabled state after reopen and backup contents. Forecast test verifies original track durations and zero overlap when bypassed even with measured profiles and smart transitions configured.
- An isolated synthetic-audio station verified enabled default, CSRF and stale revision rejection, processed → bypass after a completed current track, disabled-state restart, and bypass → processed with previous smart/manual preferences preserved.
- After bypass settled, 397 captured direct-stream MP3 frames and 230 HLS segment MP3 frames matched source-library compressed-frame hashes exactly. Both captures decoded successfully. This verifies compressed-frame copying on the test fixture, not bit-perfect PCM, sample-gapless boundaries or device compatibility.
- Re-enabling processing produced changed output frames. Source media were not rewritten.
- Chrome against the exact candidate verified the real switch, save/reload in both states, disabled-but-retained transition settings and layouts at 1440/390 pixels without horizontal overflow or JavaScript errors.
- The exact signed binary was installed from 0.8.2 via the host updater in the isolated station. Health/version and MP3 output passed; the old engine could open the additive table extension.
- The production station's container identity remained unchanged throughout tests. No production installation was requested.

Private evidence: private/sound-switch-20261219. Schema 10 and runtime ABI 1 remain unchanged. Background measurement may continue while output processing is bypassed.
