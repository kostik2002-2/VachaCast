# Repeated imports and duplicate browsing — 28 November 2026

Runtime source fc4e5ba, version 0.5.0, schema 10.
Binary SHA-256:
7cf7a1e4a90c392dd40604c778c2ac966094b71146318ccd15ea5ce40d34262c

Implemented independent random upload IDs/paths and removal of the audio-hash
uniqueness constraint. Metadata-only virtual duplicates filter appears immediately
after Unassigned; normal editor/deletion/move actions and twenty-row pagination
remain available. Search stays within duplicates; shrinking pages clamp correctly.

Validation:
- 53 Rust tests pass in offline WSL, including a schema-9 table rebuild that
  compares every prior table/row and checks foreign references. Clippy with denied
  warnings, release build, JavaScript and changed Python syntax checks pass.
- Disposable HTTP fixtures import identical MP3 twice with distinct IDs and
  independent cover paths; both MP3 copies match source bytes. Identical FLAC
  uploads also succeed. Metadata groups include differing audio and albums,
  normalize case/whitespace, recompute after edits/deletion, exclude deleted
  rows, retain the other copy, and paginate a 24-record group as 20+4.
- The existing 120-record sorting fixture passes all/search/main/additional/
  unassigned cases without ID omissions or repetitions.
- Full isolated administration integration passes owner auth/CSRF, import format/
  cover/size/protocol restrictions, preview ranges, metadata and cover editing,
  individual/bulk/playlist deletion, playing-track protection and cleanup.
  Real MP3 retrieval continues during imports; HLS health is fresh.
- Installed Comet 157.0.8103.51 on a disposable station performs actual picker
  repeat uploads, duplicate navigation, editor audio playback, metadata changes,
  individual and bulk deletion, within-duplicates search, 20+1 pagination and
  deleting the last item on the last page. Widths 1440/390/320 have no horizontal
  overflow; the 320-pixel screenshot was visually inspected. No JavaScript errors.
- Only the isolated server test project was updated. Verified coherent backups
  and the old image remain privately available. All 17 preexisting tables and
  their rows survive migration before resume; 68 existing rows include historical/
  deleted entries. Existing credentials, settings, memberships, broadcast intent,
  website, media, covers, trash and unrelated containers are preserved.
  MP3 retrieval of 32768 bytes and a five-second FFmpeg HLS decode pass.
- Read-only installed Comet checks find 27 active tracks and zero matching
  artist/title groups, agreeing with a full-catalog comparison. Menu order,
  schema 10, served asset hashes and the same three viewport widths pass;
  settings, playlists and broadcast state remain unchanged.

Harness corrections: old expectations for rejected repeats and restored IDs
were updated for independent uploads; obsolete schema and login-throttle
expectations were aligned with current behavior. New HTTP fixtures use deletion's
204 response; the browser wait uses a function compatible with the existing CSP.
The new checks initially ran against the previous release before compilation
finished; their runner now waits for the verified new build. No security policy
or password-throttle implementation was changed.

No public push or station switch. Rollback to schema 9 requires its coherent
backup plus old image; an older engine refuses the migrated database.
