# Library management validation — 2026-11-26

Installed and validated on the isolated test server on 2026-11-26: authenticated preview, separate metadata/cover editor and confirmed deletion to retained server trash. Implementation checkpoint: ab508a0. Existing owner credentials retained; no public station deployment.

## Completed in isolated Linux laboratory
- Eight Rust unit tests passed, including preserved history, queue removal, deleted-track re-import and recovery of an interrupted file move.
- cargo clippy --offline --locked -- -D warnings passed; JavaScript syntax checks passed.
- Release binary built from the current source. No new package versions; tower is now a direct dependency already present transitively.
- Real HTTP/import/Icecast integration: 15 check groups passed. New checks cover authenticated exact-byte audio Range/HEAD, metadata edits without audio changes, stale revisions/CSRF/Origin rejection, JPEG/PNG/WebP conversion, rejected SVG/oversized images, cover removal, current-track deletion protection, queue removal, retained trash and re-upload restoration.
- A real MP3 listener continued receiving bytes without stream errors during imports and administrative mutations; HLS health remained fresh.
- Chromium 158.0.8127.0 exercised the compiled engine: actual preview media clock advanced, metadata/cover saves worked, invalid image was rejected, deletion cancel/confirm worked, deleted audio re-imported, batch uploads and login/logout regressions passed.
- Library and editor at desktop 1440 × 1000 and narrow 390 × 844 had no horizontal overflow; no page errors, CSP errors or external resource requests were reported. Browser harness was corrected to await the cancelled confirmation before registering the next handler; no CSP relaxation was needed.

Machine-readable local evidence: validation/library-integration.json and validation/library-browser.json. Raw screenshots and temporary media remain private.

Runtime executable SHA-256: 2126eb106fa39aea44cc038d3be00b5eb021d1eff506e3385c5e127d32030310.
Runtime archive SHA-256: 66b188d71589af4bb9f98b247de161522f78b5bee2dd28a8b34f752dc2306824.

## Installed Comet and audio validation
- Windows Comet 157.0.8103.51, isolated headless profile, real SSH-tunneled test server: uploaded one new synthetic MP3, decoded preview (media clock advanced past 0.2 s), saved Cyrillic artist/title/album, replaced/removed cover, verified exact audio Range bytes, cancelled deletion, confirmed deletion and re-uploaded the same audio to restore the same ID.
- Library/editor desktop 1440 × 1000 and narrow 390 × 844 layouts passed; both editor captures visually inspected. Reload/logout and anonymous audio rejection passed; no page errors or CSP errors.
- Server FFprobe confirmed 320000 bit/s, 44100 Hz stereo. Stored MP3 SHA-256 equals the uploaded input after editing, deletion and restoration. Five-second HLS decode passed without errors; upload staging empty.
- Verified backup integrity, preserved rollback image, protected production configuration and all other running container identities/start times. The original public stream remained readable. Existing owner records, audio and artwork were compared with the pre-update backup.
- Private evidence remains in library-install-result.json, library-deployed-comet.json, library-installed-audio.json, library-preservation.json and audit-result.json. No private infrastructure, credentials, music or screenshots are bundled in source.

## Limits
Trash copies and old artwork versions take disk space; retention/cleanup and a restore page are not implemented. The original server files used for tests are synthetic. No physical iPhone/TV, long-running load/recovery acceptance, 600-second offline browser guarantee or completed release licensing is claimed.
