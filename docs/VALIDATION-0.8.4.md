# Validation — VachaCast 0.8.4, 2026-12-19

Candidate SHA-256: b970043bc54ada3533ed60b785ecfec97f51e0ee3277adcd546e4ad9a69336e7.

- Locked offline build, cargo fmt, 78 Rust tests and Clippy passed. Added bounds/fallback and forecast checks; existing schedule, introduction, bypass, backup and migration tests pass.
- An isolated synthetic-audio station used real imports and the background analyzer on fading tails, strong attacks and quiet introductions. Observed fade → attack overlaps were 2.0010, 2.0022 and 2.0007 seconds; ordinary attack → next-track overlaps ranged from 0.6493 to 0.6509 seconds.
- Quiet-entry overlap was about 2 seconds. Frequency-isolated level at 120–220 ms after the cue, compared with 700–800 ms of the same quiet introduction, differed by 0 to -0.01 dB across three entries. This checks that the new entry avoids a multi-second fade-in; it does not claim subjective or device-level listening validation.
- Complete HLS segments contained 230 intact MPEG-1 320 CBR frames each. Joined HLS audio decoded without errors; direct MP3 returned audio. Decoded stereo sample peak on the fixture capture was 0.80034, below full scale.
- Original imported MP3 files remained byte-identical to their source fixtures.
- Chrome against the exact candidate verified the revised smart-transition explanation, enabled processing/smart controls, save/reload and bypass controls at 1440/390 pixels without horizontal overflow or JavaScript errors.
- The exact signed binary was installed from 0.8.3 through the host updater in the isolated station; health/version and MP3 output passed.
- The separate production station was not updated and its container identity did not change. Tests use synthetic audio; no station tracks, covers, configuration or private evidence are distributed.

Private evidence: private/smart-overlap-20261219. Schema 10 and runtime ABI 1 are unchanged. Existing profiles are reused; a library rescan is not required.
