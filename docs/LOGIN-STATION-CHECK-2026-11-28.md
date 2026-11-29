# Login station name and Site navigation — 28 November 2026

Source checkpoint: a29c117. Version 0.5.0; SQLite schema remains 9.

The signed-out page receives only the station name from persisted radio settings.
It renders below the VachaCast logo using textContent. Empty or whitespace-only
names hide the entire paragraph. Existing authenticated identity updates also
refresh the login label. Long names can wrap at any character.

The external navigation label is now «Сайт» in Air, Library, Settings, About and
the track editor. Destination /, target _blank and rel noopener are unchanged.

Validation completed before deployment: 51 existing Rust tests pass in the offline
WSL pipeline, warnings-denied Clippy and musl release build pass; shell.js passes
Node syntax checking. The first compile caught a moved Option value in the draft;
the corrected if/else branch completed the pipeline.

Static binary SHA-256:
fb1670404bedf2ef7f1c3bb45e8bc10614c9dc7227e0bd7e7eb0d3418c086a30

Installed only in the isolated test project. A verified coherent backup and prior
image are retained privately. All 17 existing tables were compared before resume;
45 tracks, saved credentials, settings and broadcast revision/intent survive.
MP3 retrieval (32768 bytes) and five-second FFmpeg HLS decoding pass. Other
containers, public station, website, media, artwork and configuration are unchanged.
Loopback binding and container restrictions are retained.

Installed Comet 157.0.8103.51 passes: actual persisted name matches login,
anonymous bootstrap contains only authentication flag and station name, all five
page links show «Сайт», logout/login access guards work, and served JS/CSS hashes
match local source. Widths 1440/390/320 have no horizontal overflow; the mobile
screenshot was visually inspected. Browser-only response fixtures verify empty and
whitespace names have zero layout height, hostile HTML remains plain text and long
unbroken names wrap. No owner settings were changed for fixtures. Library,
playlists, broadcast and saved settings are unchanged; no JavaScript errors.
The initial harness incorrectly compared dynamic playback runtime state; comparing
saved playback settings fixed the harness, without an application change.
Private reports and rollback artifacts remain excluded from Git. No public push.
