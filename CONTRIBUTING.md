# Contributing

Keep changes small and avoid adding services without a measured need. Preserve
the distinction between MP3 frame copy and decoded/mixed/re-encoded playback.
Never test against production music with write permissions, existing station
ports, running station services or its web root.

Run `cargo fmt --check`, `cargo test --locked` and `cargo clippy --locked -- -D warnings`.
For audio changes also run importer, real source playback, frame identity,
transition, HLS decode and browser offline tests. Compilation is not acceptance.

Do not include runtime data, generated fixtures, site artwork, private reports
or credentials in patches. Test destructive inputs only in an isolated environment.

Installer checks: python -m unittest discover -s installer -p 'test_*.py' -v.
Manual configuration checks: python -m unittest discover -s tools -p 'test_server_config.py' -v.
Some GUI and native-Caddy tests require their documented platform or local fixture.
