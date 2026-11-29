# Centered login —27November2026

Signed-out library and Air forms now center horizontally/vertically in the
viewport, using a minimum100dvh main region, equal padding and no old6vh card
margin. The signed-out footer is hidden. Authenticated pages retain their
normal main/footer layout. Short viewports grow/scroll instead of cropping
the card above the visible page. This is a CSS-only correction.

Installed runtime source d2612e531d56d4432e686a23af12d1578f99664b,0.2.1/schema6.
Static musl SHA256:
2459c1e62bad1bffc44cee0f346d4a61f7b21289bd36c2716eb8da69a0942f3e.
Offline build39tests/fmt/clippy/release passed. Coherent backup/schema6 checks,
preservation of all13 tables and owner state, MP3 read32768bytes and5s HLS decode
passed on only the isolated test instance. The separate public station and
other containers/site/media/covers/trash/env were unchanged.

Installed Comet157.0.8103.51 passed both login-form centering/footer/equal-control
checks,25 authenticated page/viewport checks, login/logout/defaultAir/menu/logo
and safe return paths; noJS errors and owner catalog/settings/playlists/broadcast
matched before/after. Anonymous viewport measurements:
1440x900 card460x371.328125 at490,264.328125;
390x844 card366x323.328125 at12,260.328125;
320x568 card296x312 at12,128.
Each card center matches its viewport center within1px. At844x390 the taller
card starts at y24 with natural vertical scrolling, with no horizontal overflow.
The initial extra screenshot pass encountered ERR_ABORTED during repeated
navigation; a single anonymous navigation followed by viewport resizes passed.
The mobile screenshot was visually inspected privately.
