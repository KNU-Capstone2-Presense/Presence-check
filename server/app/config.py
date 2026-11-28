import os
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class Settings:
    data_dir: Path
    threshold_ms: float | None = None
    samples: int = 10
    warmups: int = 2
    probe_timeout: float = 2.0
    interval: float = 0.1

def load_settings() -> Settings:
    default = Path(__file__).resolve().parents[1] / 'data'
    return Settings(Path(os.getenv('ATTENDANCE_DATA_DIR', str(default))).resolve())
