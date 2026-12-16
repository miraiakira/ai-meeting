import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[4]
ModelName = Literal["kotoba-whisper-v2.0", "ruby-asr-1.7b"]
MODEL: ModelName = "kotoba-whisper-v2.0"
RUBY_MODEL: ModelName = "ruby-asr-1.7b"
DEFAULT_MODEL: ModelName = RUBY_MODEL


class Settings(BaseModel):
    data: Path = Field(default_factory=lambda: (ROOT / os.getenv("KOTOBA_DATA_DIR", "data")).resolve())
    web_port: int = Field(default_factory=lambda: int(os.getenv("KOTOBA_WEB_PORT", "3000")), ge=1, le=65535)
    api_port: int = Field(default_factory=lambda: int(os.getenv("KOTOBA_API_PORT", "8000")), ge=1, le=65535)
    max_upload_gib: float = Field(
        default_factory=lambda: float(os.getenv("KOTOBA_MAX_UPLOAD_GIB", "8")), gt=0
    )
    max_duration_hours: float = Field(
        default_factory=lambda: float(os.getenv("KOTOBA_MAX_DURATION_HOURS", "8")), gt=0, le=24
    )

    def initialize(self) -> None:
        self.data.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name in ("models", "uploads", "results", "database", "temp"):
            (self.data / name).mkdir(mode=0o700, exist_ok=True)

    @property
    def model_path(self) -> Path:
        return self.data / "models" / MODEL

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_gib * 1024**3)


def supports_mlx() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def local_environment(data: Path) -> dict:
    hardware = {}
    if platform.system() == "Darwin":
        import plistlib

        try:
            summary = subprocess.check_output(
                ["system_profiler", "SPHardwareDataType", "-xml"],
                stderr=subprocess.DEVNULL, timeout=8,
            )
            hardware = plistlib.loads(summary)[0]["_items"][0]
        except (OSError, ValueError, subprocess.SubprocessError, IndexError, KeyError):
            pass
    return {
        "os": platform.mac_ver()[0] or platform.system(),
        "arch": platform.machine(),
        "chip": hardware.get("chip_type") or hardware.get("cpu_type") or platform.processor(),
        "memory": hardware.get("physical_memory"),
        "diskAvailableBytes": shutil.disk_usage(data).free,
        "mlxSupported": supports_mlx(),
        "ffmpegAvailable": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
        "python": platform.python_version(),
        "dataPath": str(data),
    }
