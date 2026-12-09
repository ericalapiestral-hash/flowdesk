"""Verify that the installer and electron-updater metadata agree."""
import base64
import hashlib
import json
import os
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
package = json.loads((root / "package.json").read_text(encoding="utf-8"))
version = package["version"]
if os.getenv("GITHUB_REF_TYPE") == "tag" and os.getenv("GITHUB_REF_NAME") != f"v{version}":
    raise SystemExit(f"Release tag must be v{version}")
expected = f'{package["build"]["publish"]["owner"]}/{package["build"]["publish"]["repo"]}'
if os.getenv("GITHUB_REPOSITORY") and os.environ["GITHUB_REPOSITORY"].casefold() != expected.casefold():
    raise SystemExit(f"Updater points to {expected}. Update package.json before releasing from another repository.")

installer_name = f"FlowDesk-Setup-{version}-x64.exe"
installer = root / "dist" / installer_name
with installer.open("rb") as file:
    if file.read(2) != b"MZ":
        raise SystemExit("Windows installer header is missing")
    file.seek(0)
    sha512 = base64.b64encode(hashlib.file_digest(file, "sha512").digest()).decode()
metadata = (root / "dist" / "latest.yml").read_text(encoding="utf-8")
for key, value in (("version", version), ("path", installer_name), ("sha512", sha512)):
    if not re.search(rf"^{key}: ['\"]?{re.escape(value)}['\"]?$", metadata, re.MULTILINE):
        raise SystemExit(f"Update metadata {key} does not match the installer")
blockmap = installer.with_name(installer.name + ".blockmap")
if not blockmap.stat().st_size:
    raise SystemExit("Update blockmap is empty")
print(f"{installer_name} and update metadata verified")
