# VachaCast settings and branding — candidate, 2026-11-27

Prepared in the local owner project, **not deployed to the isolated VPS**. The
public station/site and actual owner password/catalog were not touched.

- VachaCast 0.2.0: Settings, About, approved logo/favicon/login image, shared sticky
  right navigation on library, Air, editor, Settings and About. Desktop/mobile
  screenshots from Chromium 158 and installed Windows Comet 157 visually inspected.
- Schema5→6 only adds station identity and persisted credentials. Migration check
  compares every old table and preserves existing pause/revision. CAS validation,
  session/CSRF/Origin enforcement, missing fields, overlong/control text and stale
  writes tested. Station identity appears in nowplaying JSON; private site stays
  independent.
- Password current/new/confirmation, old-password refusal, independent PBKDF2
  verification, all-session revocation, restart persistence, renewed login and
  explicit env-disable tested. Only random disposable fixture passwords changed.
- Actual downloaded SQLite bytes pass integrity_check and include station/access
  settings. Storage sizes agree with fixtures; temporary exports are removed.
- 37 Rust unit tests pass; fmt, clippy with -D warnings, JS syntax and Python compile
  pass. Authoritative WSL musl build also passes 37 tests, clippy and release build.
- New tools/settings_test.py passes 5 groups against a disposable real engine and
  Chromium 158: all 5 pages at 1440/1024/768/390/320, no root overflow, sticky top,
  login-return path, save/reload, backup download and password/relogin/logout.
- Installed Comet 157.0.8103.51 repeats the workflow against the actual static
  candidate in a disposable WSL instance (not VPS): all 5 pages at 1440/390/320,
  logo/favicon, right desktop navigation, fixed header, save/reload, download
  integrity, password rotation/relogin/logout, no JS/CSP errors. Fixture contains
  one disabled synthetic UI record; actual audio is covered by the Linux suites.
- Legacy real HTTP/import/Icecast suite passes 19 groups; audio bytes unchanged,
 262144 stream bytes observed without errors. Pause suite passes 4 groups, including
  12-second pause beyond Icecast timeout, schedules, restart and 920 exact original
  MP3 frames decoded from HLS. Frame transport/encoding code was not changed.

An initial Comet verifier run failed to delete its downloaded test database due
only to an open Python SQLite handle; cleanup was corrected. One subsequent run
failed to observe the save-feedback text despite persisted values; a full retry
passed. Its cause was not established; this report does not claim it was fixed.

Transitions remain copy/no overlap; source silence/delay remain. Moscow timezone
and the existing repeat policy are informational. Crossfade, gain, adjustable
repeat time windows, automated backups/retention, browser restore, long soak and
physical phone validation are not implemented/tested in this change. Database
export excludes music, artwork, private env and site. See SETTINGS.md and
validation/settings.json. No repository, site or image was published.
