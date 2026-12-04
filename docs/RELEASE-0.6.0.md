# VachaCast 0.6.0

Windows installer 0.4.3 contains this engine and enables the signed-update host
bridge for new stations. Existing 0.5.x installations need the one-time bootstrap
in UPDATES.md; the Windows wizard still refuses to overwrite an existing station.

- Public listener count now includes recent MP3 and HLS audio clients.
- The owner broadcast monitor follows its local MP3/HLS selection for current,
  history and upcoming entries, including when playback has not started.
- Active HLS playback in the MSE player follows ID3 audio cues. Native HLS falls
  back to the server's delayed preview; exact native Safari alignment was not tested.
- Metadata refreshes without Play and when returning to the tab.
- The owner panel can request installation of a newer signed compatible release
  through a limited host updater. See [UPDATES.md](UPDATES.md).

Listener counts estimate active clients from successful audio delivery in the
last 90 seconds. They are not unique people or a guarantee of audible playback.
Restarts interrupt MP3 and rebuild the configured HLS delay.

Validation: 66 Rust tests, formatting and Clippy; seven host-updater tests; actual
Docker signed upgrade and failed-candidate rollback with SQLite restore;
headless Chrome monitor, HLS cues, CSRF/authentication, update button and narrow
layouts. The final signed 0.6.0 binary was tested. No database migration or new
Rust dependency was introduced (SQLite schema 10, runtime ABI 1).
