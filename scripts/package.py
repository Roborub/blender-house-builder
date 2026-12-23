"""Zip the add-on into dist/, ready for Blender's Install from Disk."""

import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "house_builder"


def main():
    manifest = tomllib.loads((SOURCE / "blender_manifest.toml").read_text())
    target = ROOT / "dist" / f"{manifest['id']}-{manifest['version']}.zip"
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(SOURCE.rglob("*")):
            if path.suffix in {".py", ".toml", ".cs"}:
                archive.write(path, path.relative_to(SOURCE).as_posix())
    print(target)


if __name__ == "__main__":
    main()
