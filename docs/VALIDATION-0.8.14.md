# VachaCast 0.8.14 validation

- Formatting, all 84 Rust tests, Clippy, release build and JavaScript syntax check passed.
- Chrome on an isolated station verified collapsed supplemental fields, manual save, queued refresh after outage, replacement of populated title and composer, preservation of a missing producer response, new cover and hidden controls with the module disabled.
- Checked the public lookup endpoint using two audio fingerprints and a legacy text query. Supplemental catalog fields vary with the recording and catalog availability.
- Applied signed 0.8.14 over 0.8.13 in the isolated lab and checked MP3 output. The lab also played HLS before upgrade.
