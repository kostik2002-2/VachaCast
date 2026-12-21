# VachaCast 0.8.16 validation

- Formatting, locked offline Rust tests, Clippy and release build passed. A regression test checked reading legacy reports and separating label hints from maker credits.
- Headless Chrome against a generated-audio lab with a simulated catalog response verified manual category input, manufacturer preservation, explicit hint selection, save, outage, retry and module gating.
- Signed update from 0.8.15 in the isolated lab passed. MP3 and HLS checked before upgrade and MP3 after. No production engine installation.
