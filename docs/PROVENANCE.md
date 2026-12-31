# Source provenance

Source: maxxxbond/pentad, GPL-3.0-only, commit `d919cbbad847f3a42c56f28c730b0ede15f529d0`. Authors: maxxxbond and the Pentad contributors (see upstream Git history). Initial extraction byte-for-byte, with corresponding source SHA-256 values:

- `tools/pentad_file_tool.py` → `src/pentad_tools/engine/pentad_file_tool.py`: `c3d40cdffe4bb203ff8d5e5dd56d1530bfd05d6182729cf3e5eb7d80092964d7`
- `tools/pentad_tool_archive.py` → `src/pentad_tools/engine/pentad_tool_archive.py`: `17670274ae1b110eb47a3b4bbe4f60305d386c5a95ea9ed55a01479e3379ea05`
- `tools/pentad_tool_core.py` → `src/pentad_tools/engine/pentad_tool_core.py`: `d4ee64c8bacb198f5245f8bad2c14f1f485fd3644b91dc0f7c0e656444dd44bc`
- `tools/pentad_tool_image.py` → `src/pentad_tools/engine/pentad_tool_image.py`: `0301183e2260bd482e11e7ff04ad688db6e3dd7336b135fa94fdf648098d5386`
- `tools/pentad_tool_media.py` → `src/pentad_tools/engine/pentad_tool_media.py`: `647abb64314383fd2fea79375314f17495171d130b5a9577723ba12d119cd70d`
- `tools/pentad_tool_pdf.py` → `src/pentad_tools/engine/pentad_tool_pdf.py`: `1efb302604e1fcaa2673849bce8605ada0ceb5c36f5af8d794c2d2ea8cb27c12`

Subsequent backport: the bounded APNG resize guard in `pentad_tool_image.py` is from Pentad commit `7833a2ce9505d8f5b15ed827c0c9774f1a26703c` (GPL-3.0-only); the image engine is no longer byte-identical to the initial extraction.

The local registry publishes only the nine documented operations. Upstream files include other functions that are not public standalone entrypoints. New host, protocols, tests and packaging: GPL-3.0-only. This checkout does not bundle Qt, encoders or codecs.

The original `LICENSE`, `TRADEMARK.md`, and all eleven files under `LICENSES/` are retained byte-for-byte from the same commit, including notices for assets used elsewhere in Pentad. The [NOTICE](../NOTICE) and [third-party scope](third-party/README.md) distinguish this inherited inventory from the standalone wheel contents.
