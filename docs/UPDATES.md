# Signed engine updates (0.6.0)

The owner panel checks hourly for a newer stable release from `kostik2002-2/VachaCast`.
“Доступно обновление” appears only for a newer version with a valid Ed25519-signed
manifest. Installing requires an authenticated owner session, CSRF token and
confirmation. Checks do not install updates automatically.

## One-time host setup

Existing installations require an operator to install the 0.6.0 engine and host
helper once. Windows wizard 0.4.3 enables the helper for new installations;
it does not upgrade existing stations.
Copy the release's `updater/` directory into the installation, verify the release
and public key through a trusted channel, then run as root (adjust paths/project/port):

```sh
python3 /opt/vachacast/updater/install.py --root /opt/vachacast --public-key /opt/vachacast/updater/release-public.pem --current-version 0.6.0 --project vachacast --api-url http://127.0.0.1:18880 --enable-timer
```

Requires Linux x86-64, Python 3, OpenSSL with Ed25519, Docker Compose, systemd,
root-owned installation/configuration, and the standard engine UID 10001.
The engine stays unprivileged and receives no Docker socket. A root host worker
reads a bounded request file; it accepts only a check or an explicitly selected
newer version. It cannot accept custom download URLs or shell commands.

## First upgrade from 0.5.1

This procedure is for the standard root-owned installation at `/opt/vachacast`,
project `vachacast`, loopback API port 18880, with no updater installed yet.
Keep an independent backup as described in BACKUP.md. Use the actual installed
old version in `--current-version`; do not mark an old engine as 0.6.0.

Run in a root shell. The subshell stops on an error, and the download directory
must be new. Check the release/public key through a trusted channel before running
downloaded code. No music or site directory is extracted over the installation.

```sh
(
set -eu
test ! -e /opt/vachacast/updater
mkdir /root/vachacast-update-0.6.0
cd /root/vachacast-update-0.6.0
base=https://github.com/kostik2002-2/VachaCast/releases/download/v0.6.0
curl -fLO "$base/VachaCast-0.6.0-linux-x86_64.tar.gz"
curl -fLO "$base/VachaCast-update.json"
curl -fLO "$base/VachaCast-update.json.sig"
curl -fLO "$base/VachaCast-0.6.0-linux-x86_64.engine"
curl -fLO "$base/SHA256SUMS.txt"
sha256sum --check --ignore-missing SHA256SUMS.txt
tar -xzf VachaCast-0.6.0-linux-x86_64.tar.gz --no-same-owner updater/agent.py updater/install.py updater/release-public.pem
python3 updater/install.py --root /opt/vachacast --public-key /root/vachacast-update-0.6.0/updater/release-public.pem --current-version 0.5.1 --project vachacast
python3 /opt/vachacast/updater/agent.py --root /opt/vachacast --install-staged /root/vachacast-update-0.6.0
python3 -c 'import json,urllib.request; s=json.load(urllib.request.urlopen("http://127.0.0.1:18880/healthz",timeout=10)); assert s["healthy"] and s["version"]=="0.6.0", "Upgrade not verified"; print("0.6.0 verified")'
python3 updater/install.py --root /opt/vachacast --public-key /root/vachacast-update-0.6.0/updater/release-public.pem --current-version 0.6.0 --project vachacast --enable-timer
)
```

OpenSSL with Ed25519, Python 3, Docker Compose and systemd must already be
available. If the updater directory exists, stop and inspect its version,
configuration and pending transaction rather than overwriting it. Check real
playback afterwards; HLS needs to rebuild its delay. The staged command's exit
code alone is not proof of success: the explicit health/version assertion above
must pass before enabling the timer.

## Status file permissions

The host service uses `UMask=0077`. The agent explicitly sets the public
`data/updates/status.json` mode to 0644 before publishing it, so engine UID 10001
can read the signed-release result. Private updater state remains root-only (0600).
Without this explicit mode, the API reports updates disabled and hides the button
even when the host has found a newer release. A host-helper correction is separate
from installing an engine release and does not require restarting the broadcast.
See [notification verification](UPDATE-NOTICE-CHECK-2026-12-06.md).

## Installation and recovery

The worker verifies the fixed release assets, signature, binary hash, size and
runtime ABI. It creates a new local image from the existing runtime, stops only
this project's engine, backs up the stopped SQLite database and configuration,
then replaces only the engine image. Music, artwork and site files are preserved.

Success requires the expected health version and MP3 audio bytes, unless the
station was intentionally paused. On failure it restores the prior image and
coherent database. An interrupted installation is recovered on the next worker
tick; a failed recovery requires operator attention. Backups and prior images
are retained under `updater/backups/`; there is no automatic backup pruning.

MP3 disconnects during replacement. HLS must accumulate its configured delay
again (about ten minutes at a 600-second delay). Health success does not mean
the delayed HLS window is already ready. Sessions may require signing in again.

Only binary-only releases compatible with runtime ABI 1 and SQLite schema 10
are accepted. Runtime dependency changes, database migrations, signing-key
rotation and updater-code changes require a separate reviewed host procedure.
The worker itself is not replaced by a downloaded engine binary.

## Publishing a compatible release

Keep the signing private key outside the repository and server archive; retain
a secure backup. The tracked public key is the only accepted signing identity.
Use `tools/sign_update.py --help` to prepare:

- `VachaCast-update.json`
- `VachaCast-update.json.sig`
- `VachaCast-VERSION-linux-x86_64.engine`

Upload these three assets to the matching stable GitHub release after testing
the exact signed binary, upgrade, failure recovery and real audio. Preparing
local assets does not publish them. The 0.6.0 server archive additionally
contains dependency notices; binary-only updates reuse the existing runtime.
