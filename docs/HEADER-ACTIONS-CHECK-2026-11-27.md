# Header actions installed — 27 November 2026

Installed in the isolated test project after explicit cp authorization.
Air no longer has a Refresh button; automatic polling is retained.
The media library and Air heading areas contain only the live-status badge.
Open Player and Log Out are in their top navbar on both pages.
Header owner actions are hidden until login; Open Player retains its original
URL/blank target/noopener. Air logout uses the session CSRF token, hides the
workspace and stops/unloads its audio source. Editor unchanged.

Prepared release and JS checks passed. Local isolated real-server/browser
checks passed at1440/390/320 for placement, auto polling, both logout paths and
hidden unauthenticated actions. New deployed Comet157 checks passed at the same
widths, including real MP3 playback across automatic updates and stopping audio
on logout. Actual owner catalog/playlists before/after matched; no library
mutation POSTs were made. Header desktop and narrow screenshots visually checked.
One navigation check initially exceeded5s; full repeat with a15s visibility wait
passed. Cause of initial delay was not established. Native playback reached
currentTime>1 after7.453s; no immediate-start guarantee.

Before update a consistent backup/rollback image was saved. Canary on a copy
preserved schema4, settings/bags/counter/origins and existing tables/queue.
All44 track records, source names/memberships and media were preserved.
Health, private API access checks and real MP3 bytes passed. Other containers,
listener site and protected configuration were unchanged.
No audio/backend/scheduler behavior changed, no schema migration. Full audio
and Rust suites were not rerun for this UI-only change. The existing scheduler
browser test was adapted to wait for auto updates; syntax checked, not rerun.

Binary SHA256:
a47d20c91b72a062600a221b91b3f690719c976d3f42d8d0e23ce6e968520805
Runtime archive SHA256:
f81ea6ffa0053485ed6519dc5059b23e8a09b2f68d782bdbf0358fc5917b2aac
