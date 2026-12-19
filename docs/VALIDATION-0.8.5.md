# Validation — VachaCast 0.8.5, 2026-12-19

Candidate SHA-256: 153a1789bb30d08c38e9143ae0bedaeedb5d6cdbbbc248d1219b026537dd0377.

- Locked offline build, cargo fmt, 82 Rust tests and Clippy passed.
- New database tests cover adjacent interval-jingle replacement, scheduled-jingle replacement without an unintended interruption, a folder event becoming due during an ordinary jingle, persistence across restart, factual admin history and public-gallery jingle flags.
- An isolated synthetic-audio station verified the actual sequence main → folder intro → its reserved song → main, with the colliding ordinary scheduled jingle skipped. HTTP checks verified future/history intro rows in both MP3 and cue-anchored HLS admin views, public-list exclusion and public jingle flags.
- Direct MP3 returned audio and HLS audio decoded successfully. The audio DSP and smart-transition implementation are unchanged from 0.8.4.
- The common audio-block interruption path retains a cheap indexed existence check; collision lookahead is resolved only for due cuts. Read-only lookahead and forecasts share the pure slot-priority rule.
- The exact signed final candidate installed from 0.8.4 through the host updater in the isolated station; health/version and MP3 output passed.
- Chrome against that final candidate verified intro rows in both admin lists, all four existing admin footer links, the owner-site credit, and the site's existing music-only presentation filter.
- Site layouts at 1440×1000, 390×844 and 844×390 had no horizontal overflow or credit/player intersection and produced no JavaScript errors. Private owner assets were used only for the isolated visual check and are not distributed.
- HTTP checks verified one credit per root document, CSS delivery, correct HEAD length and unchanged site-file bytes. The engine decorates UTF-8 root index.html up to 2 MiB; other static files retain ordinary serving behavior.
- Read-only deployment inspection confirmed that the working site's requests pass through the engine. Its station container identity stayed unchanged throughout this task; no production installation was requested.

Private evidence: private/jingle-credit-20261219. Schema 10 and runtime ABI 1 are unchanged. Site files, media, private infrastructure details and superseded local candidates stay outside Git and release assets.
