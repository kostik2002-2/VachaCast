# Sequential batch uploads — 2026-11-26

Status: **installed on the isolated test VPS and validated through Comet on 2026-11-26**.
Source checkpoint: bdd4d7b54851ca7d6b86eb21f569f8dc3c42a1ea. Earlier SSH timeouts were resolved; key-based access succeeded. Only the test engine was replaced, after a verified database/files backup and preservation of the previous runtime image. Owner settings and credentials were retained.

## Behavior
Select several FLAC/MP3 files in the existing upload form. Each file has its own result: added, duplicate, rejected or not sent. A duplicate or invalid file does not prevent later valid files from importing. Connection loss, expired authorization, an occupied importer or an unknown job result stops unsent files without automatic retries. Check the library before sending again.

The browser sends only one file and waits for its terminal import result before sending the next. The existing single-import limit, authentication, CSRF, codecs, audio transport and HLS implementation are unchanged. Multiple-file metadata comes from each file's tags; manual overrides remain available for a single file. The queue exists in the open tab only and is not restored after closing it.

## Checks completed
- JavaScript syntax validation passed.
- Linux release binary built offline from the previously validated backend source plus new embedded UI assets.
- The real HTTP/import/Icecast integration suite passed all 11 groups, including byte-identical MP3 import, FLAC conversion, concurrency, import failures, cleanup and ongoing MP3/HLS playback.
- Chromium 158.0.8127.0 ran the real compiled engine in an isolated temporary laboratory. A mixed four-file batch rejected an invalid-bitrate MP3, identified a duplicate, then imported a new FLAC and MP3. Per-file results and totals matched the library.
- Single-file metadata, Unicode search, login/logout and session reload passed.
- Invalid extension and empty-file rejection did not prevent processing the following file. HTML-like filenames were rendered as text.
- Busy-server and interrupted-connection cases sent one request and left the remaining file unsent, with no automatic replay.
- Desktop 1440 × 1000 and narrow 390 × 844 viewports had no horizontal overflow, page errors, CSP errors or external resource requests.
- Installed Windows Comet 157.0.8103.51 separately passed the batch UI contract against a private local HTTP fixture, including sequential requests, per-file metadata, duplicate/error continuation, busy-server stopping and both viewport widths. This fixture does not validate real codecs or server deployment.
- Comet narrow-layout capture was visually inspected.

## Installed server validation
- Isolated headless Comet 157.0.8103.51 on the owner's Windows computer uploaded four real files through the SSH tunnel: FLAC, invalid-bitrate MP3, valid MP3 and a repeated MP3. Four requests produced two additions, one rejection and one duplicate, with the expected per-file states and individual tags.
- Login, persisted catalog after reload, logout, anonymous catalog rejection, online stream status and desktop/narrow layouts passed. No page errors, CSP errors or horizontal overflow were observed; narrow capture was visually inspected.
- Server FFprobe confirmed both added files are MP3 320000 bit/s, 44100 Hz, stereo. The uploaded MP3 hash equals the input hash, confirming no second encoding.
- FFmpeg decoded five seconds from the test HLS stream without errors. Web-upload staging was empty afterward.
- Existing test audio hashes, listener site, protected production configuration hashes and all other container identities/start times remained unchanged. The production stream was independently readable after installation.
- Private evidence: batch-install-result.json, batch-deployed-comet.json, batch-installed-audio.json and audit-result.json; none is bundled in the source tree.

Runtime executable SHA-256: `013293591d9f4e8ee248ab2ff03ed5bfc74a1fb88bb0e4608eb49556324846cd`.
Runtime archive SHA-256: `33e08e7a1cc2434c4ee2ab364db1da83f1fed9e43e2ea4ed5aaec478f52b7a1f`.

Raw screenshots, Comet fixture evidence and infrastructure details remain private. This check does not certify a physical phone/TV, long-running load, a fresh 600-second offline browser test, full Stage 1 acceptance or completed release licensing.
