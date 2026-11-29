# Local Air monitor modes

The MP3/HLS switch sits on the right of the gray audio-control bar in Air.
It changes only that monitor. Its value is stored under
vachacast-air-monitor-mode in this browser's local storage. A new browser defaults
to MP3. It never writes broadcast, delivery, scheduling or station settings.

MP3 uses the protected /admin/monitor.mp3 stream. HLS uses the protected
/admin/monitor-hls/live.m3u8 manifest and matching immutable segment paths.
The read-only /admin/api/monitor reports HLS readiness independently of the
station website's selected delivery mode: the monitor can use HLS while the
website uses MP3, and vice versa. All endpoints require the owner session.
The private audio paths are excluded from public listener statistics.

Switching while playing reconnects the local player and attempts to continue
listening; changing mode while paused keeps it paused. HLS uses a 600-second
target delay. If the server has not yet published the needed window, a local
waiting message is shown and readiness is retried. There is no MP3 fallback
presented as HLS. Switching back cancels the pending HLS attempt.

The current-track card, progress and history/forecast lists remain the server
timeline. The HLS monitor note explicitly explains its audio is ten minutes
behind those lists. Existing broadcast-pause synchronization remains in place.
Leaving the page or logging out destroys the monitor and pending requests.

hls.js 1.6.19 is embedded with its Apache-2.0 license. No CDN is requested.
Its worker is disabled here; MSE requires media-src blob: in the existing strict
admin CSP. No unsafe-eval or inline script exception was added.
