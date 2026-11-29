# Library pagination — 28 November 2026

Source checkpoint d908795, version 0.5.0, schema 9 unchanged.

Library API returns at most 20 tracks per page. A single server constant controls
offsets, limits and page_size. The UI uses the returned page_size for the range,
Previous/Next boundaries and moving back after removal of the last page item.
Search and playlist changes continue resetting to the first page.

Validation: 51 Rust tests, warnings-denied Clippy, offline musl release and Node
JavaScript syntax pass. The existing isolated library-order integration fixture
passes with 120 disabled metadata rows across six pages, including search and
all/main/additional/unassigned filters. All IDs retain order without duplicates
or omissions; global media stats and original track rows remain unchanged.
The fixture's old schema expectation was updated from 6 to the current 9.

Binary SHA-256:
2066cd538d8dfdb4a4f294ff602bb8aa7477b258714fb6ecc6194efcd080e327

Installed only in the isolated test project, with verified coherent backups and
prior image retained. Existing tables, settings, credentials, catalog/memberships
and broadcast intent/revision were preserved. MP3 reads 32768 bytes and HLS decodes
for five seconds. Public station, other containers, website and media are unchanged.

Installed Comet 157.0.8103.51 passes actual API-to-row checks: the current 27 active
tracks render as pages of 20 and 7 with no repeated IDs. Previous/Next stop at
boundaries, selections clear when changing pages, search resets to page one,
empty results disable both buttons, and playlist/unassigned filters work.
Widths 1440/390/320 have no horizontal overflow. Served JS matches local source;
owner settings, playlists and broadcast state are unchanged. No JavaScript errors.
No public push or public station switch.
