"""The manifest a release attaches next to the display firmware."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("manifest", ROOT / "esphome/firmware/manifest.py")
assert spec is not None and spec.loader is not None
manifest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manifest)

BOARD = "waveshare-esp32-s3-touch-lcd-7"


def test_the_manifest_points_at_the_tags_own_download(tmp_path: Path) -> None:
    ota = tmp_path / "ota.bin"
    ota.write_bytes(b"made-up firmware")
    data = manifest.manifest(BOARD, "1.8.0", "v1.8.0", ota)
    assert data["version"] == "1.8.0"
    [build] = data["builds"]
    assert build["chipFamily"] == "ESP32-S3"  # ESPHome compares it with its variant
    assert build["parts"] == [{"path": f"{BOARD}.factory.bin", "offset": 0}]
    assert build["ota"] == {
        "path": f"https://github.com/florianschuele/hubbub/releases/download/v1.8.0/{BOARD}.ota.bin",
        "md5": hashlib.md5(b"made-up firmware").hexdigest(),
        "summary": "Hubbub 1.8.0",
        "release_url": "https://github.com/florianschuele/hubbub/releases/tag/v1.8.0",
    }


@pytest.mark.parametrize(
    ("board", "version", "tag"),
    [
        (BOARD, "1.8.0", "v1.8.1"),
        (BOARD, "1.8", "v1.8"),
        ("guition-esp32-s3-4848s040", "1.8.0", "v1.8.0"),
    ],
)
def test_wrong_versions_and_boards_are_refused(
    tmp_path: Path, board: str, version: str, tag: str
) -> None:
    ota = tmp_path / "ota.bin"
    ota.write_bytes(b"x")
    with pytest.raises(SystemExit):
        manifest.manifest(board, version, tag, ota)


def test_each_board_has_a_firmware_and_the_package_a_version() -> None:
    for board in manifest.BOARDS:
        assert (ROOT / f"esphome/firmware/{board}.yaml").is_file()
    package = (ROOT / "esphome/packages/hubbub-display.yaml").read_text()
    [version] = re.findall(r'^  hubbub_version: "([0-9.]+)"$', package, re.M)
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert f'version = "{version}"' in pyproject  # one of the places a release sets


def test_each_firmware_can_follow_githubs_download_address() -> None:
    """GitHub sends release files on to a signed address of about 1000 characters.

    With ESPHome's default request buffer of 512 bytes the display never found
    an update (1.8.0); the request for that address has to fit.
    """
    for board in manifest.BOARDS:
        config = (ROOT / f"esphome/firmware/{board}.yaml").read_text()
        [size] = re.findall(r"^  buffer_size_tx: (\d+)$", config, re.M)
        assert int(size) >= 2048, board
