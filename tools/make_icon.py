"""Generate ``assets/app.ico`` (multi-resolution) from the runtime-drawn icon.

The application draws its icon at runtime (see :mod:`src.gui.icons`) so no
binary asset is stored in the repository. Windows, however, needs a real
``.ico`` file for the executable, the shell shortcuts and the installer, so this
helper renders the same icon into every standard size and packs them into a
single Vista-compatible ICO (PNG payloads).

Usage::

    python tools/make_icon.py [output_path]

The default output path is ``assets/app.ico`` relative to the project root.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

# Allow running the script directly from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SIZES = (16, 24, 32, 48, 64, 128, 256)


def _png_bytes(pixmap) -> bytes:
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice

    buffer = QByteArray()
    device = QBuffer(buffer)
    device.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(device, "PNG")
    device.close()
    return bytes(buffer)


def build_ico(output: Path) -> Path:
    from PyQt6.QtWidgets import QApplication

    from src.gui.icons import app_icon

    app = QApplication.instance() or QApplication(sys.argv[:1])
    frames: list[bytes] = []
    for size in SIZES:
        pixmap = app_icon(size).pixmap(size, size)
        frames.append(_png_bytes(pixmap))

    count = len(frames)
    offset = 6 + 16 * count
    header = struct.pack("<HHH", 0, 1, count)
    entries = bytearray()
    payload = bytearray()
    for size, blob in zip(SIZES, frames):
        dimension = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII",
            dimension,
            dimension,
            0,
            0,
            1,
            32,
            len(blob),
            offset,
        )
        payload += blob
        offset += len(blob)

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(bytes(header) + bytes(entries) + bytes(payload))
    del app  # keep a reference until now; QApplication is process-wide anyway
    return output


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[1]
    target = Path(argv[0]) if argv else root / "assets" / "app.ico"
    if not target.is_absolute():
        target = root / target
    build_ico(target)
    print(f"Wrote {target} ({target.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
