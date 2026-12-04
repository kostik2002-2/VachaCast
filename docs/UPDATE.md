# Update and rollback

For the 0.6.0 signed owner-panel update procedure, supported runtime and recovery
limits, see [UPDATES.md](UPDATES.md). The historical schema notes below remain
relevant when planning a manual migration.

Before updating: record current image IDs, configuration hashes, health and
working audio; make a verified SQLite/settings backup. Preserve the old image
under a private rollback tag. Never prune unrelated Docker images or volumes.

Build and test the replacement Rust binary outside the radio VPS. Package the
runtime image under a **new version tag** for released versions; the development
`0.1.0-test` tag is mutable and is not a production release identifier.

Update only this installation's Compose project. During development, after
checking the project label, `docker compose up -d --no-deps engine` replaces only
the test engine. Replacing its binary interrupts the test stream and invalidates
the old HLS session; no seamless-update claim is made. It does not affect a
separate existing station.

Verify health **and actual playback**, current metadata, MP3 frame continuity,
HLS and resource usage. A process responding to HTTP alone is insufficient.
If these fail, restore the prior image and compatible configuration, start
only this test project, and repeat real audio checks.

Schema 4 adds durable playlist settings, random bags, play origins and the main
completion counter. Additional playlists remain off by default; existing records,
memberships and main queue are preserved. A schema-3 binary refuses schema4.
Rollback must stop only this project and restore its prior coherent database,
media/configuration and image. Do not restore a backup over a live database.
See PLAYLISTS.md for one-shot at-most-once and restart semantics.

The Windows first-install wizard does not update an existing station. Version
0.6.0 adds signed binary-only updates through a separately installed host worker;
updates require an owner click. Long broadcast soak and load testing remain
separate acceptance work. No seamless update or production-load guarantee is made.

Schema5 adds broadcast_control with durable paused intent and revision. Upgrading
from4 defaults to running without changing old tables, playlists, queue or bags.
An older schema4 binary refuses5; restore the prior coherent DB/media/image for
rollback. Preserve owner pause intent across future updates. A paused restart
stays paused but does not restore the former in-memory audio frame offset.

Schema6 adds station identity and persisted owner credentials without changing old tables. Keep the pre-upgrade schema5 backup: an older binary refuses6. A rollback must restore that coherent database and the previous image. After password rotation, the saved verifier takes precedence over the bootstrap env password; removing env still disables administration.
