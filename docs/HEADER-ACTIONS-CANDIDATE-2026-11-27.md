# Header actions candidate — 27 November 2026

Status: prepared and verified locally, NOT installed on the owner PC or server.
CodexPro was not accessed because this request had no cp: instruction and the
owner's rule requires explicit CodexPro authorization.

Base Git checkpoint:51630e8. Header owner controls are now in the top navbar on
the media library and Air pages. Each heading area retains only its live status.
Open Player keeps target=_blank/rel=noopener. Log Out remains owner-session/CSRF
protected; actions are hidden until login and after session expiry/logout.
Air's manual Refresh control and its JS references are removed;2s automatic
polling remains. Air header logout hides the page and pauses/removes audio src.
Track editor unchanged. No audio/scheduler/backend changes.

Validation: release --locked and both JS syntax checks passed. Isolated real
HTTP server with a temporary empty catalog and headless Chromium verified:
header placement and no duplicate body controls, no Refresh button, automatic
Air polling, authenticated header visibility, working logout from both pages
with the actual backend CSRF check, stopped/unloaded audio after Air logout,
and1440/390/320 widths without horizontal overflow. No JS errors.
Full audio/Rust suites not rerun for this UI change.

Existing scheduler browser test updated to wait for automatic polling when
testing errors, empty state and session expiry, rather than clicking Refresh.
It was syntax checked; that full fixture suite was not rerun.
