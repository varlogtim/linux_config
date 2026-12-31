"""Downloads (urllib), sha256 checks, and unpacking (tarfile / zipfile). No curl, no external tar."""
from __future__ import annotations

import hashlib
import shutil
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from .log import LcError


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(url: str, dest: Path, sha256: str | None = None, *, retries: int = 3) -> Path:
    """Fetch `url` to `dest` once (the cache is keyed by the caller: app-version-filename); verify if asked."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        part = dest.with_name(dest.name + ".part")
        source = url.removeprefix("file://")
        if source.startswith("/"):
            shutil.copyfile(source, part)
        else:
            for attempt in range(1, retries + 1):
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "linux_config-lc"})
                    with urllib.request.urlopen(req, timeout=60) as resp, part.open("wb") as out:
                        shutil.copyfileobj(resp, out)
                    break
                except OSError as e:
                    if attempt == retries:
                        raise LcError(f"download failed: {url}: {e}") from None
                    time.sleep(2 * attempt)
        part.rename(dest)
    if sha256 and (got := sha256_of(dest)) != sha256:
        dest.unlink()
        raise LcError(f"sha256 mismatch for {url}\n   expected {sha256}\n   got      {got}")
    return dest


def unpack(archive: Path, into: Path, *, kind: str, strip: int = 0) -> None:
    into.mkdir(parents=True, exist_ok=True)
    if kind == "zip":
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                target = into / info.filename
                z.extract(info, into)
                mode = info.external_attr >> 16
                if mode and not info.is_dir():
                    target.chmod(mode & 0o777)
        return
    with tarfile.open(archive) as t:
        members = []
        for m in t.getmembers():
            parts = PurePosixPath(m.name).parts[strip:]
            if not parts:
                continue
            m.name = str(PurePosixPath(*parts))
            if m.islnk():
                m.linkname = str(PurePosixPath(*PurePosixPath(m.linkname).parts[strip:]))
            members.append(m)
        extra = {"filter": "tar"} if hasattr(tarfile, "tar_filter") else {}
        t.extractall(into, members=members, **extra)
