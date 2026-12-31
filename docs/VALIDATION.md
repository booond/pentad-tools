# Validation
Run on each target before calling it supported. Offscreen tests verify real Qt handlers and helper processes, but do not validate native file pickers, a compositor session, portal permissions, distro packages or packaging for each target.

Release gates: install a clean wheel without Quickshell or Hyprland; show native Wayland and X11 windows; choose and drop files; run, cancel and confirm output paths, MIME types and collision handling; check missing dependencies. Test GNOME and Plasma Wayland, Hyprland, Niri and X11 on distro CI or hardware. Distribute native packages/Flatpak only after testing their actual backend availability and file selection/grants.

## Local evidence for this alpha (2026-12-25)

- Host: Debian 13.7 x86-64, Python 3.12.16 and PySide6 Essentials 6.12.1. No shell process or compositor configuration used. Verified a wheel installation into an isolated venv, not only imports from the checkout.
- 12 unittest cases: actual Qt button → helper → WebP result; two same-named inputs and keyboard reorder; explicit cancel on a real helper using a deliberately slow substitute image backend; graceful missing dependency; real checksums, image conversion/resizing/rotation, PDF merge order/text export, FFmpeg GIF/FLAC, Tesseract OCR; collision avoidance, protocol rejection and Unicode paths. The old source files remain byte-for-byte identical to their provenance checksums.
- Core interoperability tested independently: a v1 file-job payload made by pentad-core produced the same digest and filename through this CLI and Pentad's original worker.
- Rendering/interaction used Qt's offscreen platform, not a physical desktop. Xvfb could not establish a local listening socket; Weston 14 enabled its headless output but failed when creating its default display socket on this host. Neither proves interoperability on a live GNOME, Plasma, Hyprland or Niri session. OCR text quality varies with language packs; image/video format support depends on installed delegate/encoder builds.

## Expanded local catalog (2026-12-31)

- 17 public operations, using the existing extracted engine and the same v1 runner. Eight newly exposed operations cover QR/barcode reading, image metadata removal/compression/PDF creation, PDF compression/splitting/whole-document rotation/150-dpi rendering.
- 21 real offscreen GUI/CLI contract tests passed in an isolated cloud fixture: PySide6 Essentials 6.8.2, ImageMagick 7.1.1-43, qpdf 12.2.0, Ghostscript 10.05.1, Poppler, qrencode 4.1.1 and ZBar 0.23.93. Verified read-only QR output, no input changes, explicit run/cancel, collision avoidance, PDF page count/rotation/resolution, default option validation and smaller-only compression. No live Wayland/X11 compositor test.
- A 300-switch isolated Qt fixture between existing image conversion and PDF merge measured 1,200 → 300 dependency probes after coalescing option refresh and reusing the dependency result. Median 36.746 → 14.633 ms; these are synthetic GUI method timings, not application startup or whole-desktop performance.
- A clean wheel was built and installed into a separate target; discovery returned 17 operations, and its real barcode CLI decoded all three styled QR fixtures without writing outputs.
- Optional converter availability depends on each distro's installed codecs/delegates and security policy. No runtime package or protocol change.

## Typed options and image geometry parity (2026-12-31)

- 25 CLI actions / 22 basic GUI actions. Three host-facing actions are frame metadata, stamp-checked crop, and OCR language discovery. All 23 overlapping Shell file actions accept their actual option/count contract; the 7 remaining unsupported actions are PDF lock/unlock, marked vertical video, subtitles/silence trimming and archive extraction/creation. Required fields in extract/delete/crop were tested with explicit values. No runtime fallback, permission or package change.
- 27 offscreen/CLI tests including real fit/fill/resize, source stamp and crop, refusal of APNG, partial PDF rotation/extraction/deletion, 72/150/300 dpi, OCR language, checksum verification, actual short video compression/trim/size/GIF, invalid options and working Qt forms. The 17 unchanged upstream image geometry, HEIF and MPO fixture tests also passed when run against the synchronized engine. Test environment as above; no live compositor verified.
- Clean installed wheel: discovery 25 CLI / 22 GUI, real frame/crop and language discovery. Eight offscreen form checks at 1/1.25/1.5/2 device-pixel ratios, 620×450 light and 335×320 dark; selected fit parameters and Run remained reachable. Existing two-tool 300-switch microbenchmark preserved 300 dependency probes; same-run median 12.925 ms for the 17-operation candidate vs 16.128 ms for typed fields, including new form validation. This is roughly 0.011 ms additional per switch, not end-to-end startup.

## Barcode decoder ownership

35/35 local tests passed, including actual ZBar + qrencode fixtures for Unicode, leading/trailing whitespace, multiple lines, CR/LF, CDATA delimiter, binary data and multi-code image, malformed XML/limits, exact counts, output bounds and recovery. Confirmed the signed-byte Base64 corruption in native ZBar 0.23.93 (upstream PR 311); the corrected shared decoder returns the raw exact bytes and never guesses positional association across mismatched records.
- Clean installed candidate decoded all six native synthetic text payloads exactly, including CR/LF, CJK and emoji. Separate installed CLI fixture medians (12 runs) were 116.204 ms plain XML and 128.051 ms for the Unicode/Base64 recovery case; distinct inputs, not an end-to-end startup comparison. The existing 17 upstream image geometry/HEIF/MPO tests also passed again.

## Cold discovery and isolated launcher

The installed prior and optimized wheels produced identical results on randomized paired synthetic fixtures (20 measured runs each, four warmups). Median list 39.004 → 33.031 ms, checksum 102.542 → 63.895 ms, and barcode 117.202 → 88.683 ms; the discovery probe count was 29 → 9. These are CLI timings, not whole-desktop startup. 38 standalone and 17 original geometry/HEIF/MPO tests passed. The Shell client uses the additive package version when present and retains compatibility with older protocol-1 owners.

## PDF password operations

- 27 public CLI actions / 24 basic GUI actions. 25 of the Shell's 30 file actions accept their actual option/count contract, including exact password whitespace; the remaining five are vertical video, subtitles, silence trimming and archive extraction/creation.
- 45/45 installed-wheel tests passed with native fixtures and offscreen Qt, including real AES-256 protect/unlock, Unicode/leading/trailing whitespace, wrong password, actual 127-byte boundary and rejection of 128 bytes, source/collision preservation, private output permissions, older qpdf rejection before creating the argument file, a separate random owner password, masked confirmation and clearing both fields on dispatch/failure, secret-bearing diagnostic redaction, and terminating a waiting qpdf stand-in without leftover arguments, partial output or running child.
- Eight actual offscreen form checks at 1×/1.25×/1.5×/2× device-pixel ratios and 620×450 light / 335×320 dark. Both secret fields and Run are reachable and stay within the window; a mismatched confirmation blocks Run. No real desktop, native file dialogs or distribution packages were tested. Temporary-file deletion is normal cleanup, not forensic erasure.
