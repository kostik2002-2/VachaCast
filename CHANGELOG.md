# Changelog

## 0.8.16

- Separate release label hints from phonogram makers and offer editable work categories.

## 0.8.15

- Keep ISRC internal when displaying and saving the six additional track fields.

## 0.8.14

- Edit additional track metadata and request a fresh lookup. See [release notes](docs/RELEASE-0.8.14.md).

## 0.8.13

- Add optional fingerprint lookup, durable retries and guidance for incomplete metadata. See [release notes](docs/RELEASE-0.8.13.md).

## 0.8.12

- Keep the playlist settings scrollbar inside the form. See [release notes](docs/RELEASE-0.8.12.md).

## 0.8.11

- Cache versioned covers and use 128px thumbnails in admin lists. See [release notes](docs/RELEASE-0.8.11.md).

## 0.8.10

- Start optional metadata lookup during audio preparation for admin uploads. See [release notes](docs/RELEASE-0.8.10.md).

## 0.8.9

- Refresh library metadata and cover art when background autofill completes. See [release notes](docs/RELEASE-0.8.9.md).

## 0.8.8

- Optional track autofill for new admin uploads with persistent installation and switch. See [release notes](docs/RELEASE-0.8.8.md).

## 0.8.7 — 2026-12-19

- Limit forecast reads to the live track, history, queue, introductions and active scheduling pools.
- Preserve concurrent edits in station and delivery settings.
- Recover folder intro files and superseded unreferenced intro covers through trash.
- Update serde_json to 1.0.157 and lint all targets. See [release notes](docs/RELEASE-0.8.7.md).

## 0.8.6 — 2026-12-19

- Autosave branded sound, smart transitions and manual overlap without a Save button.
- Show a visible three-second confirmation only after confirmed persistence; serialize rapid changes and preserve other-tab revisions.
- Restore verified state after rejected requests and confirm lost acknowledgments through a read.
- See [release notes](docs/RELEASE-0.8.6.md).

## 0.8.5 — 2026-12-19

- Prefer a folder introduction over an adjacent ordinary system-folder jingle, consuming skipped slots durably while keeping previews read-only.
- Include folder introductions in admin MP3/HLS history and forecast lists while retaining public music-only presentation.
- Link admin footer branding to GitHub and add a discreet public-site project credit without rewriting site files.
- See [release notes](docs/RELEASE-0.8.5.md).

## 0.8.4 — 2026-12-19

- Give smart transitions a bounded 0.65-second baseline and use quiet outgoing tails even when the next track starts strongly.
- Bring incoming smart-transition audio to full level over 10 ms, preserving manual fade behavior.
- Use the same smart-overlap rule for playback and forecasts; retain bypass and protected boundaries.
- See [release notes](docs/RELEASE-0.8.4.md).

## 0.8.3 — 2026-12-19

- Add an enabled-by-default «Фирменный звук» switch to broadcast/transition settings.
- Bypass all output processing and overlaps by copying source MP3 frames, preserving transition preferences for re-enabling.
- Persist bypass in settings/backups and use original durations in the bypass forecast.
- Switch at track boundaries without requiring a station restart.
- See [release notes](docs/RELEASE-0.8.3.md).

## 0.8.2 — 2026-12-19

- Edit a folder introduction's title and upload or replace its cover without rewriting audio.
- Accept valid 320 CBR MP3 introductions at 48 kHz through automatic 44.1 kHz stereo conversion; preserve compatible MP3 bytes and ordinary music import rules.
- Report specific introduction upload failures while preserving the previous attachment on rejection.
- See [release notes](docs/RELEASE-0.8.2.md).

## 0.8.1 — 2026-12-18

- Remove the jingle gain toggle from folder creation.
- Rename the edit toggle to «Выделить», retaining its description, stored setting and behavior.
- Preserve the audio engine and folder introductions from 0.8.0.

## 0.8.0 — 2026-12-18

- Protect the permanent Jingles folder and adopt an existing same-named folder without changing its identity or scheduling.
- Add a separate owner-only upload, preview, replacement and removal of each custom folder's introduction.
- Keep introductions out of the visible catalog and music history; reserve a single randomly selected song durably behind its introduction.
- Prevent interruption and crossfade within the intro/song pair; account for introduction duration in forecasts and skip unavailable introductions.
- Preserve the existing audio processing, runtime ABI 1 and schema 10 with additive tables.
- See [release notes](docs/RELEASE-0.8.0.md).

## 0.7.0 — 2026-12-12

- Автоматический фоновый анализ новых и существующих треков, обработка тишины по краям, коррекция частот и трёхполосная компрессия.
- Единый мастер-лимитер и кодирование MP3 320 для обоих потоков при любом значении наложения.
- Умные переходы с сохранением ручной длительности. При обновлении действует прежняя ручная настройка.
- Прибавка «Джинглы» для плейлиста при создании и редактировании. Назначается владельцем и действует на громкость.

## 0.6.2 — 2026-12-06

- Move the update control beside the broadcast button using the same Bootstrap sizing.
- Show a verified installation success dialog for three seconds; display actual HLS accumulation with a countdown.
- Persist the installed version's first HTTP activation date across restarts and show its Moscow date/time on the air page.
- Add an explicit update-check/install card on the settings page and external-app HLS stream links.
- Preserve schema 10, runtime ABI 1, the host updater protocol, audio processing and site files.
- See [release notes](docs/RELEASE-0.6.2.md).

## 0.6.1 — 2026-12-06

- Add an external-app HLS view at `/radio/hls/live.m3u8` with standard ID3 text and JPEG artwork, preserving the original site stream and audio bytes.
- Deliver opt-in UTF-8 ICY titles on public MP3, including Cyrillic; ordinary clients keep raw audio.
- Count the additional HLS route with the existing active-audio-client estimator.
- Ship a signed binary patch for the 0.6.0 update button; schema 10 and runtime ABI 1 are unchanged.
- See [release notes](docs/RELEASE-0.6.1.md) and [radio app setup](docs/RADIO-APPS.md) for limitations.

## 0.5.0 preview — 2026-11-29

- First public source and Linux x86-64 server bundle, with manual Ubuntu 24.04 instructions.
- Windows setup 0.4.1: original brand assets, Bootstrap desktop theme, no inner scrolling panel
  on the welcome page, useful Back navigation only, automatic close three seconds after success.
- Generic independent radio site and optional private ZIP import.
- Main rotation accepts the first uploaded track without creating another playlist.
- Complete locked-crate license materials, including source-pinned upstream supplements
  for r-efi and valuable; no station media, configuration or Docker images are distributed.
- Preserve the ten-minute HLS policy and the distinction between first accumulation and
  joining a ready stream. Public release remains experimental.


## Unreleased — SSH installation wizard, 2026-11-28

- Add a self-contained Windows installer for a new Linux x86-64 server: requirements,
  verified SSH host key, read-only preflight, admin credential creation and final plan confirmation.
- Prepare an isolated non-root Compose deployment, optional Caddy HTTPS, generated service
  secrets, protected runtime files and an initial verified database backup.
- Refuse occupied ports, conflicting Docker packages and existing installations; preserve
  data on failure. Exclude credentials from Docker build context and pass login data via stdin.
- Add executable/source checks and isolated SSH, archive, GUI and deployment tests.
  No existing station or GitHub release is changed.

## Unreleased — isolated audit, 2026-11-28

- Block common private/configuration/database/archive paths in the static site, including encoded names.
- Keep password hashing off the throttle mutex used by HTTP workers; retain credential serialization and backoff.
- Replace full-catalog reads for public snapshots and single-track editing with bounded parameterized lookups.
- Update only the SQLite dependency chain for RUSTSEC-2026-0459; preserve schema 10 and verify backup/restore.
- Reject invalid HLS window configuration before touching the prior archive or database.
- Correct stale architecture/schema validation and record measurements, cache cleanup and tested limitations in docs/AUDIT-2026-11-28.md. No public deployment.

## 0.2.0 — 2026-11-27

- Name the universal engine VachaCast; add approved logo, favicon and login imagery.
- Add shared sticky navigation, radio settings and About pages.
- Persist station name/description with revision conflicts; expose identity in nowplaying JSON.
- Add PBKDF2 password rotation with session revocation, verified SQLite download and storage information.
- Migrate schema5 to6 without changing old playback/catalog tables. Preserve legacy binary/env/API names.


## Unreleased — transfer dialog, 2026-11-27

- Move transfer to a Bootstrap arrow icon beside header trash; remove the old inline target/button.
- Open a native modal with fresh playlist revisions; choosing a destination sends one request and closes on success.
- Disable transfer with only main or no selection; keep errors in the dialog and lock pending requests.
- Validate cancellation, failure/pending states, real transfers, and narrow layouts in Chromium and installed Comet.

## Unreleased — protected main and library layout, 2026-11-27

- Forbid deleting/clearing main at UI, HTTP and database layers.
- Show a prominent current playlist heading beside the selector and Bootstrap plus icon.
- Keep search to the right of transfer/trash, remove the explanatory paragraph and style playlist links.
- Verify protection and desktop/narrow layouts in Chromium and installed Comet; see docs/LAYOUT-CHECK-2026-11-27.md.

## Unreleased — exclusive transfers and playlist deletion, 2026-11-26

- Replace additive membership with exclusive transfer, global search and linked playlist column.
- Replace selection count/remove action with confirmed bulk deletion and keep the table compact.
- Delete playlists and their tracks transactionally, keep on-air audio in permanent main and explain skipped songs.
- Roll back file moves with the database on failure; retain recoverable trash and history.
- Test real playback deletion in an isolated browser/Icecast lab and installed Comet; see docs/TRANSFERS-CHECK-2026-11-26.md.

## Unreleased — playlists, 2026-11-26

- Create a default main playlist and migrate the existing catalog once (schema 3).
- Keep new uploads unassigned; gate radio rotation on explicit main membership.
- Create playlists, filter the library and add/remove selected tracks with revision checks.
- Preserve audio on membership removal and allow membership in several playlists.
- Validate real imports, Icecast audio and the installed Comet UI; see docs/PLAYLISTS-CHECK-2026-11-26.md.

## Unreleased — library management, 2026-11-26

- Add authenticated MP3 preview with Range/HEAD, separate track editing, validated
  JPEG/PNG/WebP cover replacement/removal and optimistic revision checks.
- Add confirmed deletion to a recoverable server trash, remove future queue entries,
  protect the playing track and permit re-upload of deleted audio.
- Coordinate track selection and library changes; preserve frame-copy/HLS algorithms.
- Retain history and old cover versions; document backup and rollback implications.

## Unreleased — sequential batch uploads, 2026-11-26

- Select several FLAC/MP3 files and process them sequentially with a result for each.
- Continue after duplicate or invalid-file rejection; stop unsent files on connection,
  authorization or unknown-job failures without replaying requests.
- Preserve individual file tags for batches and manual overrides for single files.
- Installed on the isolated test VPS and validated real mixed-batch uploads in Comet,
  stored MP3 bytes and live HLS decoding. See docs/ADMIN-BATCH-VALIDATION.md.

## Unreleased — owner administration, 2026-11-26

- Add an optional Bootstrap administration page with owner login, library
  search/pagination, background FLAC/MP3 uploads and actionable import errors.
- Keep administration disabled without an explicitly configured password;
  use expiring HttpOnly sessions, CSRF/origin checks and bounded upload jobs.
- Accept metadata overrides at upload without rewriting existing MP3 audio;
  restrict media demuxers/protocols and embedded-artwork dimensions.
- Retain the audio transport, HLS and queue behavior from Comet checkpoint
  2428fde. Installed on the isolated test server on 2026-11-26; deployment
  checks are recorded in docs/ADMIN-INSTALLATION.md.

## 0.1.0 — development, 2026-11-25

- Stage 0 resource audit and isolated testing architecture.
- Stage 1 candidate: strict CLI import, SQLite queue, MP3 frame source, Icecast,
  Packed Audio HLS, compatibility API and private site test controls.
- Acceptance is documented in private stage reports; untested devices and
  production reliability are not implied by this version.
