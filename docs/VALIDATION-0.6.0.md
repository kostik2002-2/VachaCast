# 0.6.0 acceptance — 2026-12-04

The exact signed Linux x86-64 binary was built outside the station host.
SHA-256: `e89a0c5d3b5ca9f1e651447c0624e9de4d0ed07830e39f0ec0a9aa2233b3db7c`.

Passed checks:

- Cargo formatting, Clippy with warnings denied, 66 Rust tests and musl release build.
- Seven Linux host-updater tests: real Ed25519 signatures/tampering, supported
  ABI and bounded size, strict versions/HTTPS, transaction success, candidate
  failure with SQLite restore, interrupted recovery, request path/symlink
  rejection, and no-published-release handling.
- Three first-install configuration tests.
- Installer suite: 49 cases, 47 passed and two native-Caddy cases skipped on Windows.
- Fresh installer runtime archive in a separate loopback Docker project: owner
  login, neutral site, coherent baseline backup, enabled update bridge/systemd
  timer and decoded synthetic MP3. The existing runtime image was reused;
  Docker package bootstrap and public HTTPS were not repeated.
- Disposable Docker project with synthetic audio: old engine to signed 0.6.0;
  a correctly signed but broken candidate failed startup and restored the prior
  database/image with working MP3 audio. The live station was untouched by the lab.
- Headless Chrome 158: owner authentication, CSRF, invalid/stale requests,
  MP3 and HLS lists/current metadata without Play, delayed preview progression,
  active MSE ID3 audio position, visibility return, update-request button and
  1440/390/320-pixel layouts without overflow or JavaScript errors.
- Signed engine installation under the generated systemd restrictions, including
  Docker image build. Docker client state uses a writable installation-local
  directory while the service keeps ProtectHome and ProtectSystem enabled.
- Public HTTP listener integration: manifest requests excluded, HLS audio
  counted, MP3/HLS with the same identity deduplicated, a second identity counted.

SQLite remains schema 10; no Rust dependency was added. The worker's final
404-release handling was additionally tested and checked through its systemd
service without restarting the engine.

Limitations: no native Safari/iPhone or Android TV acceptance for this release;
no long-duration soak, large-audience load test, seamless update, unique-person
count, or offline-listening guarantee. A host bootstrap is needed once; future
compatible signed engine releases can then be installed from the owner panel.
