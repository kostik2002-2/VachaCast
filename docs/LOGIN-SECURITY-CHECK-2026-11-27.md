# Login screen and authentication protection —27November2026

Removed the owner-access eyebrow, login heading, library/upload description and
the administration header from the signed-out screen. Both entry forms (library
and the inline Air login after logout) show the logo and labelled password form.
Input and button have equal full width and48px height. Anonymous HTML carries
the login-mode body class before first paint; shared session handling restores
the header in authenticated workspaces. No authentication decision relies on
CSS visibility. Password-manager autocomplete/paste are retained.

The single owner now has a shared login/password-change failure budget. Every
five incorrect checks cause60/120/240/480/900seconds cooldown, capped at900.
Blocked requests do not extend it; successful login/password rotation or30minutes
without an incorrect check resets it.429 includes Retry-After and JSON delay.
Checks run before and after acquiring serialized password verification. Existing
sessions remain usable. State is in memory/reset on restart; account cooldowns
can temporarily deny a legitimate new login too. The loopback/SSH boundary,
salted600000-round PBKDF2, bounded workers, HttpOnly/SameSite cookies, Origin/CSRF
and CSP/no-store remain. No owner password change, new MFA registration or
public exposure was performed. Passkeys with user verification remain a
recommended separate enrollment step; see the linked OWASP sources in SETTINGS.md.

Validation:39 Rust tests, fmt/clippy/release, plus the owner's offline static musl
build with the same checks. Static runtime SHA256:
2afe9f5a23b14b11af4fe77b87683188c7d3891d19f5def8aca78d9ce0404eb8.
Runtime source018c9386be0d74860b936e5c04d7e3bc4c3274b7, version0.2.1/schema6.

tools/login_security_test.py used only a disposable credential/database. One bad
password-change attempt plus four bad login attempts triggered shared cooldown.
Forged forwarding headers, correct password, blocked password change and16
concurrent requests did not bypass it; no session cookie was issued. An existing
owner session and settings API stayed usable. The real60-second timeout expired
and original password authenticated. Deterministic clock tests exercised all
backoff levels/cap, automatic expiry, reset and absence of extension. Browser
checks covered minimal form/no navigation/equal controls at1440/768/390/320,
default Air login, inline Air re-login, library logout and restored header.
The existing settings/password/backup/schema migration regression also passed.

Installed only the isolated test engine after coherent backup and copied schema6
checks. All13 existing tables and owner settings/credentials/catalog/memberships
were preserved before playback.44 total track rows; pausefalse/revision6 retained.
MP3 read32768bytes and5s HLS FFmpeg decode passed. Site/media/covers/trash/env,
other containers and the separate public station were unchanged.

Actual installed Comet157.0.8103.51 passed the new signed-out form checks, all25
authenticated page/viewport checks, Air default/logo/menu/library navigation and
safe settings/About/editor returns after login. Owner catalog/playlists/settings/
broadcast matched before/after; only own login/logout used. No JS errors. No bad
password/flood test was made against the owner's installed server. Anonymous
desktop/mobile login screenshots were visually inspected and remain private.

Machine-readable isolated test result: [validation/login-security.json](validation/login-security.json).
