"""Runtime settings, read from environment variables (set by docker-compose)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    database_url: str
    ollama_url: str
    embed_model: str
    vision_provider: str
    gemini_model: str
    gemini_fallback_models: tuple[str, ...]
    vision_daily_limit: int
    secrets_dir: Path
    data_dir: Path
    nas_mount: Path
    nas_unc_prefix: str
    nas_library_subpath: str
    local_library: Path
    mml2omml_xsl: Path
    host_project_dir: str          # Windows path of the project, so local sources get addresses the user recognizes

    @property
    def nas_library_root(self) -> Path:
        return self.nas_mount / self.nas_library_subpath

    def secret_file(self, pattern: str) -> Path | None:
        """Return the first secret file matching a glob pattern, or None. The contents are never logged."""
        matches = sorted(self.secrets_dir.glob(pattern))
        return matches[0] if matches else None

    def read_secret(self, filename: str) -> str | None:
        path = self.secrets_dir / filename
        return path.read_text(encoding="utf-8").strip() if path.is_file() else None

    @property
    def gdrive_credentials(self) -> Path | None:
        return self.secret_file("*service_account*.json") or self.secret_file("gen-lang-client-*.json")

    @property
    def gemini_api_key(self) -> str | None:
        return _env("GEMINI_API_KEY") or self.read_secret("gemini_api_key.txt")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        database_url=_env("DATABASE_URL", "postgresql://mathadmin:mathadmin_local@localhost:55432/math_exams"),
        ollama_url=_env("OLLAMA_URL", "http://localhost:11434"),
        embed_model=_env("EMBED_MODEL", "bge-m3"),
        vision_provider=_env("VISION_PROVIDER", "gemini"),
        gemini_model=_env("GEMINI_MODEL", "gemini-3.5-flash"),
        gemini_fallback_models=tuple(m.strip() for m in _env("GEMINI_FALLBACK_MODELS", "").split(",") if m.strip()),
        vision_daily_limit=int(_env("VISION_DAILY_LIMIT", "200")),
        secrets_dir=Path(_env("SECRETS_DIR", ".secrets")),
        data_dir=Path(_env("DATA_DIR", "data")),
        nas_mount=Path(_env("NAS_MOUNT", "/mnt/nas")),
        nas_unc_prefix=_env("NAS_UNC_PREFIX"),
        nas_library_subpath=_env("NAS_LIBRARY_SUBPATH"),
        local_library=Path(_env("LOCAL_LIBRARY", "library")),
        mml2omml_xsl=Path(_env("MML2OMML_XSL", "MML2OMML.XSL")),
        host_project_dir=_env("HOST_PROJECT_DIR"),
    )
