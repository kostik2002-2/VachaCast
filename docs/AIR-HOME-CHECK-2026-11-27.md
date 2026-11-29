# Air as the post-login home — 27 November 2026

A normal successful owner login now opens /admin/air directly. There is no
intermediate library initialization. Explicit allowlisted return paths for
settings, About, Air and a validated track editor are still honored; invalid or
external return URLs fall back to Air. /admin remains the media-library route.
All five headers put Air first, then Media library, Settings and About. The
brand logo links to Air and its title reflects the destination.

Runtime source7613609f9d90e77e7920c0a91d45e77fc0a231c7, VachaCast0.2.1/schema6.
Static musl SHA256:
fbaa3330f1100184751be5ffcd508808410acc62dcec839ec7d38ebe73be4be5.
Installed only in the existing isolated test instance. Offline build37 existing
Rust tests/fmt/clippy/release passed; admin.js syntax passed. Existing browser
flows were updated to visit the library through the menu after login; their
Python syntax passed. Those five historical suites were not rerun in full.

Installed Comet157.0.8103.51 verified actual login defaults to Air, all five page
menus have the new order and brand destination, and clicking Media library then
the logo reaches the library then Air. Direct signed-out Settings, About and
editor links returned to the requested page after login. An external next URL
instead returned to Air. Logout/authentication and all25 viewport checks
(1440/1024/768/390/320 across5pages) passed;16px navigation gaps and no horizontal
overflow were retained. No JavaScript errors; served CSS matches source.
Desktop/mobile header images were visually inspected privately.

A coherent backup and schema6 copy checks preceded the isolated update. All13
existing tables were preserved before resuming;44 total track rows, settings,
credentials and broadcast intent false/revision6 remained. MP3 read32768bytes
and5s HLS decode passed. Site/media/covers/trash/env and other containers/public
station were unchanged. The read-only browser verifier compared owner catalog,
playlists, settings and broadcast control before/after; only its own sessions
were created/revoked. No owner metadata/password/playback-control changes.
