# VachaCast 0.8.11 validation

- Formatting, locked Rust tests, Clippy and release build passed.
- Isolated Docker lab with synthetic MP3 and FLAC. Checked MP3 and HLS playback, background metadata and cover refresh and retained selection.
- Chrome loaded a 128px thumbnail of 2,564 bytes for one 57,560-byte WebP. A repeat navigation in that session reported zero transferred bytes for that thumbnail. Individual sizes vary.
- Verified private thumbnail caching, anonymous rejection, immutable versioned cover, no-store library response and missing cover.
- Installed signed update from 0.8.10 in the lab. Confirmed MP3 output and retained settings. Lab stopped.
