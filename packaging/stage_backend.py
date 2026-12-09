"""Bundle pinned Windows runtimes and FlowDesk's web service."""
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "build" / "backend"
FONT_RELEASE = "f8d157532fbfaeda587e826d4cd5b21a49186f7c"
FONT_ROOT = f"https://raw.githubusercontent.com/notofonts/noto-cjk/{FONT_RELEASE}/Sans"
ARTIFACTS = {
    "python-3.14.11-embed-amd64.zip": (
        "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip",
        "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964",
    ),
    "pillow-13.0.0-cp314-cp314-win_amd64.whl": (
        "https://files.pythonhosted.org/packages/50/e2/7ad17747517e4c813dca78257d6bb593466f8231baf1384bc98d92745edb/pillow-13.0.0-cp314-cp314-win_amd64.whl",
        "f7cbb7a64e7ec664775195e4f81923bc8a93d9451b963f844e59118f63147a7a",
    ),
    "tzdata-2026.6-py2.py3-none-any.whl": (
        "https://files.pythonhosted.org/packages/0a/66/9a06c2227fedfd4919f0eaaa8b94377d9730882a7e4f95823c9a331ab5e1/tzdata-2026.6-py2.py3-none-any.whl",
        "0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec",
    ),
    "NotoSansCJKkr-Regular.otf": (
        f"{FONT_ROOT}/OTF/Korean/NotoSansCJKkr-Regular.otf",
        "6bcb2a0703aa137e874fc2dffa85f6c21ba9a67fa329e81b8c801663af7e992a",
    ),
    "NotoSansCJK-LICENSE.txt": (
        f"{FONT_ROOT}/LICENSE",
        "6a73f9541c2de74158c0e7cf6b0a58ef774f5a780bf191f2d7ec9cc53efe2bf2",
    ),
    "ffmpeg-9.0.2-essentials_build.zip": (
        "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip",
        "60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba",
    ),
}


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def get_artifact(cache, name):
    url, digest = ARTIFACTS[name]
    path = cache / name
    if not path.exists() or sha256(path) != digest:
        print(f"Downloading {name}", flush=True)
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as file:
            partial = Path(file.name)
        try:
            with urlopen(url, timeout=90) as response, partial.open("wb") as file:
                shutil.copyfileobj(response, file)
            if sha256(partial) != digest:
                raise RuntimeError(f"SHA-256 mismatch: {name}")
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)
    return path


def unpack(source, destination):
    with ZipFile(source) as archive:
        archive.extractall(destination)


def copy_member(archive, member, destination):
    with archive.open(member) as source, destination.open("wb") as target:
        shutil.copyfileobj(source, target)


def stage(cache):
    cache.mkdir(parents=True, exist_ok=True)
    ffmpeg_zip = get_artifact(cache, "ffmpeg-9.0.2-essentials_build.zip")
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEST.parent) as directory:
        staged = Path(directory) / "backend"
        python = staged / "python"
        app = staged / "app"
        tools = staged / "tools"
        for folder in (python, app, tools):
            folder.mkdir(parents=True)
        unpack(get_artifact(cache, "python-3.14.11-embed-amd64.zip"), python)
        (python / "python314._pth").write_text(
            "python314.zip\n.\nLib\\site-packages\n..\\app\n", encoding="ascii"
        )
        for wheel in ("pillow-13.0.0-cp314-cp314-win_amd64.whl", "tzdata-2026.6-py2.py3-none-any.whl"):
            unpack(get_artifact(cache, wheel), python / "Lib" / "site-packages")

        with ZipFile(ffmpeg_zip) as archive:
            copy_member(archive, "ffmpeg-9.0.2-essentials_build/bin/ffmpeg.exe", tools / "ffmpeg.exe")
            copy_member(archive, "ffmpeg-9.0.2-essentials_build/LICENSE", tools / "FFmpeg-LICENSE.txt")
        for name in ("NotoSansCJKkr-Regular.otf", "NotoSansCJK-LICENSE.txt"):
            shutil.copy2(get_artifact(cache, name), tools)
        shutil.copy2(ROOT / "packaging" / "THIRD-PARTY.txt", tools)
        for file in ("app.py", "trading.py", "studio.py", "kis.py", "youtube.py", "secrets_store.py", "shorts.py"):
            shutil.copy2(ROOT / file, app)
        shutil.copytree(ROOT / "web", app / "web")
        if DEST.exists():
            shutil.rmtree(DEST)
        staged.replace(DEST)
    print(f"Staged Windows x64 backend in {DEST}")


if __name__ == "__main__":
    stage(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "downloads")
