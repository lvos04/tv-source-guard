"""Settings, data-volume paths and secret references.

All user configuration and secrets live on the persistent data volume (LEONTV_DATA_DIR), never in the repo.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_SECRET_REF = re.compile(r"^\$\{([A-Z0-9_]{1,64})\}$")


@dataclass
class Settings:
    data_dir: Path
    timezone: str = "Europe/Amsterdam"
    database_url: str = ""
    probe_seconds: float = 5.0
    probe_timeout_seconds: float = 20.0
    probe_concurrency: int = 2
    max_concurrent_recordings: int = 4
    max_concurrent_live: int = 2
    recording_pre_padding_s: int = 60
    recording_post_padding_s: int = 120
    storage_budget_gb: float = 0.0  # 0 = no budget, only min_free_gb
    min_free_gb: float = 5.0
    default_bitrate_kbps: int = 6000  # storage estimate when a source has no measured bitrate
    discovery_min_score: float = 0.5
    source_retire_failures: int = 5
    source_stale_hours: int = 24
    allow_private_networks: bool = True  # LAN tuners/Enigma2/SAT>IP are normal for this app
    max_playlist_bytes: int = 10 * 1024 * 1024
    max_xmltv_bytes: int = 200 * 1024 * 1024
    http_timeout_seconds: float = 15.0
    public_base_url: str = ""  # e.g. http://truenas.lan:30080 for M3U/XMLTV links; empty = request host
    epg_sources: list[str] = field(default_factory=list)  # local paths under /config or user URLs
    epg_refresh_hours: int = 6
    sabnzbd: dict[str, Any] = field(default_factory=dict)  # {url, api_key, category}
    qbittorrent: dict[str, Any] = field(default_factory=dict)  # {url, username, password, category, save_path}
    jellyfin: dict[str, Any] = field(default_factory=dict)  # {url, api_key, library_id}
    integrations: dict[str, Any] = field(default_factory=dict)  # {mso_url, mso_token, ...} all optional
    ai: dict[str, Any] = field(default_factory=dict)  # {transcribe_url, classify_url} optional, off by default
    scheduler_interval_s: float = 15.0
    enable_scheduler: bool = True

    # ---- paths -------------------------------------------------------------------------------------
    @property
    def config_dir(self) -> Path:
        return self.data_dir / "config"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def recordings_dir(self) -> Path:
        return self.media_dir / "recordings"

    @property
    def imports_dir(self) -> Path:
        return self.media_dir / "imports"

    @property
    def live_dir(self) -> Path:
        return self.data_dir / "cache" / "live"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "cache" / "tmp"

    @property
    def downloads_dir(self) -> Path:
        return self.data_dir / "downloads"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def secrets_file(self) -> Path:
        return self.config_dir / "secrets.yaml"

    def ensure_dirs(self) -> None:
        for d in (
            self.config_dir,
            self.recordings_dir,
            self.imports_dir,
            self.live_dir,
            self.tmp_dir,
            self.downloads_dir,
            self.logs_dir,
            self.config_dir / "epg",
            self.config_dir / "import",
        ):
            d.mkdir(parents=True, exist_ok=True)

    # ---- secrets -----------------------------------------------------------------------------------
    def secret(self, value: Any) -> str:
        """Resolve "${NAME}" from env or secrets.yaml; plain values pass through."""
        if not isinstance(value, str):
            return "" if value is None else str(value)
        m = _SECRET_REF.match(value.strip())
        if not m:
            return value
        name = m.group(1)
        if name in os.environ:
            return os.environ[name]
        return str(_load_secrets(self.secrets_file).get(name, ""))

    def secret_values(self) -> list[str]:
        """Every known secret value, for log redaction."""
        vals = [str(v) for v in _load_secrets(self.secrets_file).values() if v]
        for section in (self.sabnzbd, self.qbittorrent, self.jellyfin, self.integrations, self.ai):
            for k, v in section.items():
                if any(s in k for s in ("key", "password", "token", "secret")) and v:
                    vals.append(self.secret(v))
        return [v for v in vals if len(v) >= 4]


def _load_secrets(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text()) or {}
    return data if isinstance(data, dict) else {}


def write_secret(settings: Settings, name: str, value: str) -> None:
    if not re.fullmatch(r"[A-Z0-9_]{1,64}", name):
        raise ValueError("secret name must be A-Z, 0-9, _")
    data = _load_secrets(settings.secrets_file)
    data[name] = value
    settings.secrets_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = settings.secrets_file.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        yaml.safe_dump(data, f)
    os.replace(tmp, settings.secrets_file)


def ensure_admin_token(settings: Settings) -> str:
    """First start: generate an admin token in /config/admin_token (0600). The value is never logged."""
    path = settings.config_dir / "admin_token"
    env = os.environ.get("LEONTV_ADMIN_TOKEN")
    if env:
        return env
    if path.exists():
        return path.read_text().strip()
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token + "\n")
    return token


_ALLOWED_KEYS = {f for f in Settings.__dataclass_fields__ if f != "data_dir"}


def load_settings(data_dir: str | Path | None = None) -> Settings:
    root = Path(data_dir or os.environ.get("LEONTV_DATA_DIR", "./var")).resolve()
    s = Settings(data_dir=root)
    cfg = root / "config" / "settings.yaml"
    if cfg.exists():
        raw = yaml.safe_load(cfg.read_text()) or {}
        unknown = set(raw) - _ALLOWED_KEYS
        if unknown:
            raise ValueError(f"unknown keys in settings.yaml: {sorted(unknown)}")
        for k, v in raw.items():
            setattr(s, k, v)
    if os.environ.get("DATABASE_URL"):
        s.database_url = os.environ["DATABASE_URL"]
    if os.environ.get("LEONTV_TIMEZONE"):
        s.timezone = os.environ["LEONTV_TIMEZONE"]
    if os.environ.get("LEONTV_PUBLIC_BASE_URL"):
        s.public_base_url = os.environ["LEONTV_PUBLIC_BASE_URL"]
    if not s.database_url:
        s.database_url = f"sqlite:///{root / 'config' / 'leontv.db'}"
    return s


@lru_cache
def get_settings() -> Settings:
    return load_settings()
