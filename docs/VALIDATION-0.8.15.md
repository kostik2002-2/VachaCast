# VachaCast 0.8.15 validation

- Formatting, locked offline Rust tests, Clippy and release build passed. A regression test checks preservation of the internal recording code and its omission from editor responses.
- Headless Chrome checked six visible-form controls in the expanded editor, absence of the ISRC input, manual edits, refresh, temporary outage and disabled-module behavior.
- An isolated generated-audio lab verified MP3 and HLS playback, signed upgrade from 0.8.14 and MP3 output after the upgrade. No live station upgrade was performed.
