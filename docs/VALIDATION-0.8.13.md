# VachaCast 0.8.13 validation

- Formatting, 84 Rust tests, Clippy and release build passed.
- Isolated Docker lab with synthetic MP3 input and a controlled service outage. Chrome submitted 20 files, all 20 remained in the queue, the engine restarted and the queue drained. Confirmed a manual edit survived and the cover and missing title appeared.
- Verified editor guidance for a missing match. Tested the account approval flow with fixture responses. Live link creation reached pending status only. No user approval was performed.
- Verified two real fingerprint lookup responses and a text lookup through the public service. The signed engine upgrade from 0.8.12 to 0.8.13 passed. After removing the mock authorization state from the lab, the real service returned metadata and art for a synthetic filename fallback.
- MP3 and HLS checked before upgrade and MP3 output after upgrade.
