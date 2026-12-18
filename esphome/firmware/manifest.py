#!/usr/bin/env python3
"""Write the manifest of a firmware build, for Home Assistant and ESP Web Tools.

    manifest.py <board> <version> <tag> <factory.bin> <ota.bin> > <board>.manifest.json

The display's update entity (ESPHome's http_request update) reads ``version``
and ``builds[].ota``: it offers the update when the version differs from its
own, downloads ``ota.path`` over HTTPS and flashes it only if its MD5 matches.
The path points at the tag's own download, so a release published in between
cannot mix one manifest with another build. ``parts`` is the factory image for
ESP Web Tools (relative to the manifest, as it expects).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys

REPOSITORY = "https://github.com/florianschuele/hubbub"
BOARDS = {
    "waveshare-esp32-s3-touch-lcd-7": ("Waveshare ESP32-S3-Touch-LCD-7", "ESP32-S3"),
}


def manifest(board: str, version: str, tag: str, ota: Path) -> dict[str, object]:
    """The manifest for one board's build of one release."""
    if board not in BOARDS:
        raise SystemExit(f"unknown board {board!r} (known: {', '.join(BOARDS)})")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or tag != f"v{version}":
        raise SystemExit(f"version {version!r} does not belong to tag {tag!r}")
    title, chip = BOARDS[board]
    download = f"{REPOSITORY}/releases/download/{tag}"
    return {
        "name": f"Hubbub Display ({title})",
        "version": version,
        "home_assistant_domain": "esphome",
        "new_install_prompt_erase": True,
        "builds": [
            {
                "chipFamily": chip,
                "parts": [{"path": f"{board}.factory.bin", "offset": 0}],
                "ota": {
                    "path": f"{download}/{board}.ota.bin",
                    "md5": hashlib.md5(ota.read_bytes()).hexdigest(),
                    "summary": f"Hubbub {version}",
                    "release_url": f"{REPOSITORY}/releases/tag/{tag}",
                },
            }
        ],
    }


def main() -> None:
    """Print the manifest."""
    if len(sys.argv) != 6:
        raise SystemExit(__doc__)
    board, version, tag, factory, ota = sys.argv[1:]
    for path in (factory, ota):
        if not Path(path).is_file() or Path(path).stat().st_size == 0:
            raise SystemExit(f"{path}: missing or empty")
    print(json.dumps(manifest(board, version, tag, Path(ota)), indent=2))


if __name__ == "__main__":
    main()
