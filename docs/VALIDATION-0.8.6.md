# Validation — VachaCast 0.8.6, 2026-12-19

Candidate SHA-256: b2bcb815c1e8b4534dd5e5db802748f3d95623311a3b7c404f91a661300b70ae.

- Locked offline build, cargo fmt, 82 Rust tests and Clippy passed.
- Chrome against the exact signed final candidate verified the absence of a transition Save button; both switches and manual overlap save and persist after reload.
- Success feedback is visible in the viewport at 1440/390 pixels, disappears after three seconds, and produces no JavaScript errors or horizontal overflow.
- Rapid off/on changes while responses were delayed coalesced into two sequential revision updates and preserved the final requested state.
- An injected HTTP 500 left server settings untouched and restored confirmed values with persistent error feedback.
- A real second-client revision change was preserved after the stale page received 409; no automatic overwrite or retry occurred.
- A POST whose response was deliberately lost still committed once; a subsequent GET confirmed the saved state before success feedback appeared.
- The exact signed binary installed from 0.8.5 through the host updater in an isolated synthetic-audio station. Health/version and MP3 output passed; initial MP3 and decoded HLS checks also passed.
- Changes are confined to settings HTML/JavaScript, notification CSS, package version and documentation. Rust scheduling, DSP and server handlers are unchanged from 0.8.5.
- The requested production performance investigation used read-only requests and browser traces. Detailed timings and deployment observations stay in private evidence; this release makes no backend-performance or network-cause claim.
- The working station was not updated and its container identity remained unchanged.

Private evidence: private/autosave-20261219. Schema 10 and runtime ABI 1 remain unchanged. Production credentials, traces, media and superseded local candidates are excluded from Git and release assets.
