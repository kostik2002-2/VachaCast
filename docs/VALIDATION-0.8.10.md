# VachaCast 0.8.10 validation

- Formatting, locked Rust tests, Clippy and release build passed.
- Isolated lab with synthetic audio. Checked MP3 and HLS playback, invalid upload rejection and settings installation in Chrome.
- Delayed FLAC conversion by six seconds in the lab. The completed upload response included the matched album and cover.
- Delayed the MP3 lookup by four seconds. The browser displayed the initial row, retained selection and then showed the resolved artist, title and decoded image. Library polling stopped.
- Tested the signed update from 0.8.9, MP3 output and retained installation and disabled preference. Lab stopped.

The delays exercise both completion orders. They are not production performance measurements.
