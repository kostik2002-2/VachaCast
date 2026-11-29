# VachaCast 0.2.0 — test installation, 2026-11-27

Installed only in the isolated test radio project. The public station, web
server, music and unrelated containers were not changed. No repository,
public website or image was published.

- Runtime source: commit00f76c0. Existing executable, env names, stream/API
  addresses and owner launcher remain compatible.
- A verified Online Backup and the old image were retained before replacement.
  The stopped instance also received a coherent final database/media backup.
  Recovery information stays in the owner-private installation record.
- Schema5→6 was rehearsed on two separate copies, including the freshest stopped
  database. The real stopped database was then migrated and compared before
  restarting. All11 old tables matched, including pause/revision, plays, queue,
  shuffle bags, counters, track sources and playlist settings.
-44 track records and the catalog metadata, source filenames, playlists and
  memberships are preserved. MP3 files, covers, trash, listener site and private
  env configuration are unchanged. The saved credential table remains empty:
  the original bootstrap password still works. No owner password was rotated.
- Broadcast control remained running at revision6. The test engine was restarted;
  no exact audio-offset continuity across restart is claimed.
- The engine alone uses a new versioned image. Icecast and all other running
  containers kept their original start times. Read-only filesystem, UID10001,
  dropped capabilities and loopback-only HTTP publication were verified.
- Installed MP3 proxy delivered32768 bytes; FFmpeg decoded5seconds of real HLS.
  The independent public stream remained readable.
- Actual Windows Comet157.0.8103.51 checked the installed server through its
  existing SSH forward. Settings/About, login return path, exact PNG logo/favicon,
  all5 pages at1440/390/320, right desktop navigation, sticky header and no root
  overflow passed. Desktop/mobile screenshots were visually inspected and stay
  private.
- The real database download passed SQLite integrity_check, contained44 track
  rows and the expected schema6 station settings, and was removed after checking.
  Automatic Air polling and separate-tab player/no opener passed. Native MP3
  playback started in7.454seconds and kept the same audio element across polling.
- Only the test's own login/logout and read-only backup export were submitted.
  Catalog, playlists, station settings and broadcast control matched before and
  after the browser check. No JavaScript or CSP errors were observed.
- Current limitations remain those in SETTINGS.md: copy/no-overlap transitions,
  fixed Moscow timezone, no configurable repeat time windows, no automatic
  backups/retention or browser restore. No phone or long-soak claim is made.

The earlier SETTINGS-CHECK report remains the historical pre-install candidate
validation. Current deployed evidence is in validation/settings-installed.json.
