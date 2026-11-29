# Repeated imports and duplicate browsing

Every successful upload creates a separate track ID and separate MP3/cover paths.
Identical audio is accepted, including a repeated FLAC conversion or an upload of
a previously deleted song. Valid MP3 files remain byte-identical. Codec, decode,
frame, duration, size and single-import concurrency checks still apply.

The Library menu includes «Дубликаты» immediately after «Не назначены».
Its virtual filter is available as /admin/api/library?playlist=duplicates.
All active catalog records sharing artist AND title are included, regardless of
album, audio hash or playlist membership. Unicode lowercase and collapsed/trimmed
whitespace are used for comparison. Placeholder metadata follows the same rule;
this is a name comparison, not acoustic recognition. Deleted records are excluded.
Groups are determined before search and pagination (20 tracks per page).

The list uses normal editor, individual/bulk deletion and move actions. It never
deletes automatically. Existing playing-track protection applies. Renaming or
deleting a track recalculates membership in this virtual list on refresh; a lone
remaining copy stays in the general catalog. Search stays within this view.
A shrinking last page is clamped to the last available page.

Schema 10 removes the UNIQUE constraint on tracks.audio_hash using a transactional
table rebuild. Existing IDs, paths, records, source filenames and foreign-key
references are retained. Foreign keys are checked before commit and enforcement
is restored afterwards. A nonunique audio-hash index remains. New IDs are random
256-bit values, independent of audio hashes; existing audio-derived IDs are kept.

Before installation, preserve a coherent database/media/settings backup and the
old image. A schema-9 engine refuses schema 10. Rollback therefore requires the
prior coherent backup and old image, stopping only the test engine first. Never
restore a database over a running instance. See BACKUP.md and UPDATE.md.

Checks: tools/duplicates_test.py runs actual MP3/FLAC uploads and metadata/deletion
requests in a disposable station; db::duplicates tests cover schema-9 migration,
all prior rows/foreign references, independent audio duplicates and name grouping.
