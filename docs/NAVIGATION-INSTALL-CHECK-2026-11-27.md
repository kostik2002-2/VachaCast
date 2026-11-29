# VachaCast0.2.1 — isolated test installation

Installed from runtime source22b990bb5a23d3ae0b541312578c8a28c042162f.
Static musl runtime SHA256:
`be4ab56fcfe1420df1e5d5effb7d3e1e48a2da63675c79d29f5bf6f2a9a31b86`.

A coherent backup and two isolated copy checks preceded restart of only the test
engine. All13 existing schema6 tables matched the checked snapshots exactly;
no migration was needed.44 total track rows, metadata, sources, playlists,
memberships, station settings and stored credentials survived. Existing pause
intent remained false/revision6. Site, audio, covers, trash, env, base compose,
Icecast and other containers were unchanged. The separate public station was
not modified and remained readable. Loopback/non-root/read-only/cap-drop checks
passed. Installed MP3 read32768bytes and5-second HLS FFmpeg decode passed.

Real installed Windows Comet157.0.8103.51 passed six actual header clicks with
150ms extra latency and128KiB/s throughput. No session-fetch/login round trips,
visible full-page auth placeholder or hidden header actions occurred. All seven
listed warm static resources had transferSize0. Timings including networkidle
ranged0.797–3.782seconds; these include actual server/tunnel/data/first-download
work and the artificial network conditions, and are not first-paint timings.
Pages remain ordinary documents and actual catalog/audio requests still require
the connection. There is no claim of instant or offline navigation.

All five pages fit1440/390/320px with sticky header. Actual source branding assets,
favicon, owner login/return path, settings/about data,44-row database download,
auto Air polling, native MP3 playback and new-tab/noopener player passed.
Native playback exceeded one second after7.484seconds. No owner password,
metadata, playlist, station setting or broadcast-control mutation was performed;
only the verifier's own login/logout and read-only backup export. Catalog,
playlists, settings and broadcast control matched before/after. NoJS/CSP errors.
Desktop/mobile screenshots were inspected privately and are not source assets.

[Machine-readable result](validation/navigation-installed.json).
