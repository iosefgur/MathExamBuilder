"""Source adapters: local folders, NAS folders (mounted), and Google Drive folders."""

from __future__ import annotations

import io
import os
import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterator, Protocol

from mathexam.config import get_settings
from mathexam.ingest.models import DiscoveredFile
from mathexam.ingest.rules import word_stems


class Source(Protocol):
    kind: str
    uri: str

    def iter_files(self) -> Iterator[DiscoveredFile]: ...
    def fetch(self, df: DiscoveredFile, staging_dir: Path) -> Path: ...


# ---------------------------------------------------------------- local / NAS
class LocalSource:
    """A folder readable inside the container. `uri_prefix` maps paths to the address the user sees."""

    def __init__(self, root: Path, kind: str, mount_base: Path, uri_prefix: str, sep: str = "\\"):
        """root: the folder to scan; mount_base: the container path that `uri_prefix` points to."""
        self.root, self.kind, self.mount_base = root, kind, mount_base
        self.uri_prefix, self.sep = uri_prefix.rstrip("\\/"), sep
        self.uri = self._to_uri(root)

    def _to_uri(self, path: Path) -> str:
        rel = path.relative_to(self.mount_base)
        return self.uri_prefix + (self.sep + self.sep.join(rel.parts) if rel.parts else "")

    def iter_files(self) -> Iterator[DiscoveredFile]:
        if not self.root.is_dir():
            raise FileNotFoundError(f"source folder not found or not mounted: {self.root}")
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames.sort()
            stems = word_stems(filenames)
            for name in sorted(filenames):
                p = Path(dirpath) / name
                try:
                    st = p.stat()
                except OSError:
                    continue
                yield DiscoveredFile(
                    source_kind=self.kind,
                    source_uri=self._to_uri(p),
                    # relative to the library root (not the scanned folder), so folder hints like "371" survive
                    rel_path=p.relative_to(self.mount_base).as_posix(),
                    name=name,
                    ext=p.suffix.lower(),
                    size=st.st_size,
                    mtime=datetime.fromtimestamp(int(st.st_mtime), tz=timezone.utc),
                    local_path=p,
                    sibling_word_stems=stems,
                )

    def fetch(self, df: DiscoveredFile, staging_dir: Path) -> Path:
        assert df.local_path is not None
        return df.local_path


# ---------------------------------------------------------------- Google Drive
FOLDER_MIME = "application/vnd.google-apps.folder"
GDOC_MIME = "application/vnd.google-apps.document"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MIME_EXT = {
    GDOC_MIME: ".docx",  # exported
    DOCX_MIME: ".docx",
    "application/msword": ".doc",
    "application/rtf": ".rtf",
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
}


def drive_folder_id(url_or_id: str) -> str:
    m = re.search(r"folders/([A-Za-z0-9_-]+)", url_or_id) or re.search(r"[?&]id=([A-Za-z0-9_-]+)", url_or_id)
    return m.group(1) if m else url_or_id.strip()


class DriveSource:
    kind = "gdrive"

    def __init__(self, url: str):
        self.uri = url.split("?")[0]
        self.folder_id = drive_folder_id(url)
        self._svc = None

    @property
    def svc(self):
        if self._svc is None:
            from google.oauth2 import service_account
            from googleapiclient.discovery import build

            creds_path = get_settings().gdrive_credentials
            if creds_path is None:
                raise RuntimeError("Google Drive service-account JSON not found in the secrets folder")
            creds = service_account.Credentials.from_service_account_file(
                str(creds_path), scopes=["https://www.googleapis.com/auth/drive.readonly"])
            self._svc = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._svc

    def _list(self, folder_id: str) -> list[dict]:
        items, token = [], None
        while True:
            r = self.svc.files().list(
                q=f"'{folder_id}' in parents and trashed = false",
                fields="nextPageToken, files(id,name,mimeType,md5Checksum,size,modifiedTime,version,webViewLink)",
                pageSize=1000, pageToken=token,
                supportsAllDrives=True, includeItemsFromAllDrives=True,
            ).execute()
            items += r.get("files", [])
            if not (token := r.get("nextPageToken")):
                return items

    def iter_files(self) -> Iterator[DiscoveredFile]:
        stack = [(self.folder_id, PurePosixPath())]
        while stack:
            fid, rel = stack.pop()
            items = sorted(self._list(fid), key=lambda f: f["name"])
            files = [f for f in items if f["mimeType"] != FOLDER_MIME]
            # Google Docs count as Word documents when looking for PDF twins
            stems = word_stems([f["name"] + (".docx" if f["mimeType"] == GDOC_MIME else "") for f in files])
            for f in reversed([f for f in items if f["mimeType"] == FOLDER_MIME]):
                stack.append((f["id"], rel / f["name"]))
            for f in files:
                ext = MIME_EXT.get(f["mimeType"]) or PurePosixPath(f["name"]).suffix.lower() or ".unknown"
                yield DiscoveredFile(
                    source_kind="gdrive",
                    source_uri=f.get("webViewLink") or f"https://drive.google.com/file/d/{f['id']}/view",
                    rel_path=(rel / f["name"]).as_posix(),
                    name=f["name"],
                    ext=ext,
                    size=int(f["size"]) if f.get("size") else None,
                    mtime=datetime.fromisoformat(f["modifiedTime"].replace("Z", "+00:00")),
                    external_id=f["id"],
                    external_version=f"{f['modifiedTime']}|{f.get('version', '')}",
                    drive_md5=f.get("md5Checksum"),
                    mime=f["mimeType"],
                    sibling_word_stems=stems,
                )

    def fetch(self, df: DiscoveredFile, staging_dir: Path) -> Path:
        from googleapiclient.http import MediaIoBaseDownload

        out_dir = staging_dir / "gdrive"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"{df.external_id}{df.ext}"
        if df.mime == GDOC_MIME:
            request = self.svc.files().export_media(fileId=df.external_id, mimeType=DOCX_MIME)
        else:
            request = self.svc.files().get_media(fileId=df.external_id, supportsAllDrives=True)
        buf = io.FileIO(out, "wb")
        try:
            dl = MediaIoBaseDownload(buf, request, chunksize=8 * 1024 * 1024)
            done = False
            while not done:
                _, done = dl.next_chunk()
        finally:
            buf.close()
        return out


# ---------------------------------------------------------------- resolution
def resolve_source(spec: str) -> Source:
    """Accepts a Drive URL, 'library', 'nas', a Windows/UNC path the user knows, or a container path."""
    s = get_settings()
    spec = spec.strip().strip('"')
    host_lib = f"{s.host_project_dir.rstrip(chr(92))}\\library" if s.host_project_dir else None
    nas_unc = s.nas_unc_prefix.rstrip("\\")

    lib_prefix = host_lib or str(s.local_library)
    nas_lib_unc = "\\".join([nas_unc, *PurePosixPath(s.nas_library_subpath).parts]) if nas_unc else ""
    nas_mirror = s.local_library / "nas"   # robocopy mirror of selected NAS library folders

    def lib(root: Path) -> LocalSource:
        if nas_lib_unc and root.is_relative_to(nas_mirror):
            # a copy of NAS folders: register it under the original NAS addresses, so the real share
            # later recognizes these files as already known
            return LocalSource(root, "nas", nas_mirror, nas_lib_unc)
        return LocalSource(root, "local", s.local_library, lib_prefix, sep="\\" if host_lib else "/")

    def nas(root: Path) -> LocalSource:
        if root.is_relative_to(s.nas_library_root):
            return LocalSource(root, "nas", s.nas_library_root, nas_lib_unc)
        return LocalSource(root, "nas", s.nas_mount, nas_unc)

    if "drive.google.com" in spec or re.fullmatch(r"[A-Za-z0-9_-]{25,}", spec):
        return DriveSource(spec)
    if spec.lower() == "library":
        return lib(s.local_library)
    if spec.lower() in ("library/nas", "library\\nas", "nas-mirror"):
        return lib(nas_mirror)
    if spec.lower() == "nas":
        return nas(s.nas_library_root)
    if nas_unc and spec.lower().startswith(nas_unc.lower()):
        return nas(s.nas_mount.joinpath(*PureWindowsPath(spec[len(nas_unc):].lstrip("\\")).parts))
    if host_lib and spec.lower().startswith(host_lib.lower()):
        return lib(s.local_library.joinpath(*PureWindowsPath(spec[len(host_lib):].lstrip("\\")).parts))
    p = Path(spec)
    if p.is_relative_to(s.nas_mount):
        return nas(p)
    if p.is_relative_to(s.local_library):
        return lib(p)
    if p.is_absolute():
        return LocalSource(p, "local", p, str(p), sep="/")
    raise ValueError(f"Unrecognized source: {spec!r}. Use a Drive folder URL, 'library', 'nas', "
                     f"a path under {host_lib or '/mnt/library'}, or a path under {nas_unc or '/mnt/nas'}.")
