# VachaCast: general settings and program identity

`/admin/settings` and `/admin/about` use the owner session. When unauthenticated,
the UI returns to the branded login form and then to the requested page. The
shared sticky header, logo, favicon and navigation also cover library, Air and
the track editor. All assets remain local and embedded; no CDN is required.

## Station identity

Station name (1–120 characters) and description (0–500 characters) persist in
`radio_settings`. Whitespace is trimmed; control characters are rejected. The
default is “Моя радиостанция”, with an empty description. Saving requires the
current revision; stale writes return409 rather than overwrite another tab.
Name/description are exposed in the additive `station` field of the nowplaying
JSON. They do not rewrite the separate owner-private player/site, domain,
Icecast source headers or the program name VachaCast.

Playback order, fixed Moscow schedule time, codec and current repeat rule are
shown as information. Transitions offer 0/1/2/3 seconds, with a dedicated save control and revision.
Zero copies MP3 audio frames; positive values render the output with FFmpeg.
Original library files are immutable; rendered output never replaces them.
See [TRANSITIONS.md](TRANSITIONS.md) for application timing and schedule rules. Interval/date rules remain in each playlist's settings. Configurable
artist/track time windows and a timezone selector are not implemented here.

## Password rotation

`VACHACAST_ADMIN_PASSWORD` remains the explicit enable/bootstrap setting. An absent
or empty setting disables the administration, including when a saved verifier
exists. Existing bootstrap validation (24–256 UTF-8 bytes) is retained.

The change form requires current password, a different new password and matching
confirmation. New passwords require at least24 Unicode scalar characters, at
most256 UTF-8 bytes and no control characters. The browser also enforces its
input limits. Existing env passwords are verified unchanged until first rotation.

PBKDF2-HMAC-SHA256 uses a fresh random32-byte salt, 600000 iterations and a32-byte
derived key, through the pinned RustCrypto library. Credential hashing runs on
blocking workers; bounded slots and login failure throttling remain. Comparison
does not short-circuit. SQLite stores only salt, verifier, algorithm and revision,
never the plaintext password. Successful rotation commits the verifier before
changing in-memory credentials, clears all sessions and expires the current
cookie. The page displays success and returns to login after2seconds.

The stored verifier takes precedence over the old env password across restart.
Updating the bootstrap env value alone does not reset a rotated password. For
emergency recovery, stop this instance, make a coherent protected backup, clear
its `admin_credentials` row in SQLite and set a new bootstrap env password before
starting it again. Do not do this against a running database. Multiple concurrent
engine processes sharing one database are not supported.

## Full station download

POST `/admin/api/backup/station` uses an owner session, same-origin checks and a CSRF form value. The browser streams the TAR attachment directly to disk. GET `/admin/api/backup/restore.py` supplies the matching restore utility to the owner. See [BACKUP.md](BACKUP.md).

## Database download and storage

POST `/admin/api/backup` requires session, CSRF and allowed Origin. It uses the
existing SQLite Online Backup API and `integrity_check`, never a raw copy of a
live database. A random temporary directory is0700 on Unix, outside served
paths, and is removed on ordinary success/error. At most one export runs at a
time. HTTP downloads are limited to128MiB; larger databases use the server CLI.
The response is a no-store SQLite attachment. The browser receives actual bytes;
the UI does not claim that the owner has stored the file on their disk.

The copy includes metadata, playlists, schedule and shuffle state, broadcast
pause intent, station identity and the saved password verifier. It excludes
audio, artwork, env credentials and the private public-player copy. It is
**not** a full station backup. Restoring it also restores password/schedule/pause
state; follow [BACKUP.md](BACKUP.md) in an isolated stopped installation.
Automatic scheduled backups, retention and a browser restore function are not
implemented.

Storage information reports current logical file sizes for library, covers,
trash and the SQLite/WAL files, plus catalog track count. It skips directory
symlinks and does not report disk free space or allocated filesystem blocks.

## Upgrade

Schema6 adds only `radio_settings` and `admin_credentials`. Upgrade preserves
schema5 tables, track sources, memberships, queues, bags, counters and existing
pause intent/revision. An older schema5 executable refuses6. Rollback requires
its coherent prior database/media/configuration and executable, not a forced
user_version downgrade. Version0.2.0 retains the legacy executable, env, cookie
and stream/API names so existing local launchers continue to work.

## HTTP contract

| Route | Method | Result |
|---|---|---|
| `/admin/settings`, `/admin/about` (also trailing slash) | GET | Session-validated HTML;303 to login when signed out;404 when disabled |
| `/admin/api/settings` | GET | Owner-only `{settings:{name,description,revision},timezone,transition,audio,rotation,repeat_protection}` |
| `/admin/api/settings` | POST | Session+CSRF+Origin; strict `{name,description,revision}`;200 updated settings,409 stale |
| `/admin/api/password` | POST | Session+CSRF+Origin; strict `{current_password,new_password,confirmation}`;200 success and session revocation |
| `/admin/api/backup` | POST | Session+CSRF+Origin; verified SQLite attachment |
| `/admin/api/storage` | GET | Owner-only sizes and catalog counts |
| `/admin/api/about` | GET | Owner-only program name, compiled version, author, license, experimental stage and schema |

Actual state-changing API requests still use the compatible `X-VachaCast-CSRF`
header. About links to the embedded original MIT text; dependencies retain their
licenses and the distribution audit in NOTICE remains open. The source has not
been published.

## Navigation and caching (0.2.1)

The HTML request validates the owner session on the server. Valid sessions receive
visible header actions and page structure immediately, without a whole-page auth
placeholder. Signed-out protected routes redirect303 to the login with an
allowlisted return path. API authorization/CSRF/Origin checks remain independent.
Private HTML and API responses remain `no-store`. The base64 JSON bootstrap in a
non-executable meta element contains session/CSRF and station identity only in
that private HTML; no local/session storage is used for authentication.

CSS, JavaScript, branding and license URLs carry a compiled content fingerprint.
The current fingerprint gets `public, max-age=31536000, immutable`; unversioned
or obsolete fingerprints get `no-cache`. Assets include ETags and support304.
The shared shell consumes server bootstrap instead of fetching session and
identity again on each ordinary navigation. Back/forward cache restoration
revalidates the session once without an unconditional reload. Pages remain
ordinary same-origin documents; initial asset downloads and actual track/data
requests still depend on the connection.

## Signed-out screen and throttling

The signed-out library/Air form shows the brand, password label/input and login
button; the owner-access heading/description and the administration header are
hidden. The HTML server marks an anonymous document before first paint. Shared
session handling restores the header only for an authenticated workspace. The
input and submit button have equal width and48px height; password managers and
paste remain supported. Forms retain accessible region/field names.

The single owner has one shared login/password-change failure budget, regardless
of spoofed forwarding headers. Every five incorrect password checks cause a
cooldown of60,120,240,480, then900seconds maximum. A successful login/rotation or
30minutes without an incorrect password resets this state. Blocked requests do
not prolong the cooldown; existing sessions are not revoked.429 includes both
Retry-After and retry_after_seconds. Checks run before a hashing worker is
scheduled and again under the serialized credential lock. The existing maximum
of two concurrent authentication workers,600000-round salted PBKDF2,8-hour
HttpOnly/SameSite=Strict sessions, CSRF/Origin checks, strict CSP and no-store
private responses remain. The bounded retry state is in memory and resets on
process restart; it is not a distributed or persistent attack detector. Account
cooldowns can temporarily deny a legitimate new login as well, so private
loopback/SSH access remains an important outer boundary for this test setup.

This is password authentication with throttling, not MFA. Passkeys/WebAuthn with
user verification are a recommended next authentication option against phishing;
none are enrolled automatically and the owner's password is not changed here.
The separate public station is outside this administration change.

Sources: [OWASP Authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)
(login throttling/account-lockout tradeoffs) and [OWASP MFA](https://cheatsheetseries.owasp.org/cheatsheets/Multifactor_Authentication_Cheat_Sheet.html)
(passkeys and user verification), checked27November2026.


## Delivery policy and nominal schedule time (schema8)

See [DELIVERY.md](DELIVERY.md): owner-selected direct MP3 or HLS with a600second
target delay, public read-only player policy, preserved nominal schedule dates,
compensated server starts and safe cutover validation.
