# Update notification verification — 2026-12-06

Problem: the root host worker had verified 0.6.1, but the running 0.6.0 engine's
authenticated API returned enabled=false and available_version=null. The public
status file was root-owned mode 0600 because systemd UMask=0077 masked os.open's
requested 0644. The engine's UID 10001 could not read it.

Correction: explicitly fchmod the new public status descriptor to 0644 before
writing and atomic rename. Private state and host configuration remain protected.
The host helper was patched with a checked original hash and a private backup;
the existing public status permissions were repaired. No engine update was applied.

Verified:
- Eight host-updater tests passed under WSL Linux, including the actual Agent.save
  method under umask 0077 with repeated atomic publication. Public status is 0644,
  private state is 0600, and no temporary status files remain.
- The production systemd timer consumed a check-only request, verified the release,
  and published a new readable status without losing the correction.
- The actual authenticated API returned enabled=true, current_version=0.6.0,
  available_version=0.6.1 and stage=idle.
- Chrome displayed the enabled “Доступно обновление 0.6.1” button on /admin and
  /admin/air, including a 390px viewport. No JavaScript errors. The button was
  never clicked; apply requests were blocked during the browser check.
- The engine container ID, image and start time stayed identical. Health remained
  0.6.0, MP3 returned 16384 audio bytes, HLS playlist and delayed readiness passed.
  Site hashes, music metadata and delivery settings matched the prior baseline.

The signed 0.6.1 release assets were not changed or republished. This correction
affects the host helper; binary-only engine updates do not replace that helper.
Private operational evidence is retained outside Git.
