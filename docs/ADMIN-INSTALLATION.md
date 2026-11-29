# Admin installation validation — 2026-11-26

The owner authorized installation on the isolated test server. The admin candidate is installed and enabled there; the production radio and public website were not redeployed.

## Installation
- Built the runtime Docker image on the test server and checked the configuration before replacing the test engine only.
- Installed executable SHA-256: `a96be4c5d85a7ccd3313de906ecb71bcfa1927463ebc6078679941ba5af1576a`.
- Saved a database/file backup and a rollback image before activation.
- Enabled owner authentication with a generated credential stored outside the source repository.
- Kept both test listeners bound to server loopback; owner access uses an SSH tunnel.
- Runtime remains UID 10001, read-only root filesystem and all Linux capabilities dropped.
- Verified protected production configuration hashes, container identities/start times and readable production audio after installation.

## Installed application checks
Comet Chromium 157.0.8103.51 ran in an isolated headless profile on the owner's Windows computer through the SSH tunnel.
- Owner login, authenticated catalog, anonymous catalog rejection and logout passed.
- Actual FLAC and MP3 files uploaded through the form and appeared in the library.
- Manual artist/title/album values and Cyrillic search passed.
- Duplicate upload was rejected; authenticated reload retained the session.
- Desktop viewport 1440 × 1000 and narrow viewport 390 × 844 had no horizontal overflow. Full-page captures were visually inspected.
- No page errors or CSP violations were reported.
- Server-side FFprobe confirmed both resulting files are MP3, 320000 bit/s, 44100 Hz, stereo.
- The imported MP3 SHA-256 equals the original input SHA-256; no second encoding occurred.
- A five-second HLS decode with FFmpeg completed without errors.
- Temporary web-upload staging was empty after completion.

Raw deployment, Comet and audio-check evidence remains private on the owner's computer. No credentials, infrastructure inventory, music or screenshots are included in this source tree.

## Limits
This installation check does not certify a physical iPhone or Android TV, a fresh 600-second offline browser test, or complete Stage 1 acceptance. Existing-track editing, deletion, cover replacement and queue administration remain future work.
