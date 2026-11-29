# Header navigation spacing — 27 November 2026

The shared header had16px gaps within navigation and session-action groups, but
24px between those groups on desktop and20px at mobile breakpoints. The three
CSS declarations now use1rem consistently (16px at the default root font size).
No JavaScript, authentication, database or audio behavior was changed.

Installed only in the existing isolated test instance from source
d1f571b94189f838294f6ab635055f4284dcfde5. Static musl binary SHA256:
452b1dfeb0cbdc606f8a0029756909c7ffbe04a997ab696648f733659e21bde6.
The offline build passed37 existing tests, fmt and clippy. A coherent backup and
schema6 copy checks preceded replacement of only the test engine. Settings,
credentials, catalog, memberships and pause intent/revision were preserved;
MP3 read32768bytes and5s HLS decode passed.

Installed Windows Comet157.0.8103.51 checked all five admin pages at
1440/1024/768/390/320px (25 views). Computed column gaps for all three groups were
16px; bounding-box distances for every adjacent pair on the same row were16px.
No horizontal overflow or JavaScript errors. Served CSS exactly matched source.
Owner catalog, settings, playlists and broadcast control matched before/after;
only the verifier's own login/logout was performed. Desktop/mobile header images
were visually inspected privately. The separate public station was unchanged.
