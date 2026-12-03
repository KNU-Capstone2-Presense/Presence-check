import os
from dataclasses import dataclass
from pathlib import Path
from .network import parse_networks

@dataclass(frozen=True)
class Settings:
    data_dir: Path
    threshold_ms: float | None = None
    samples: int = 10
    warmups: int = 2
    probe_timeout: float = 2.0
    interval: float = 0.1
    allowed_student_networks: tuple[str, ...] = ()

def load_settings() -> Settings:
    default = Path(__file__).resolve().parents[1] / 'data'
    networks = parse_networks(os.getenv('ATTENDANCE_ALLOWED_NETWORKS', ''))
    return Settings(Path(os.getenv('ATTENDANCE_DATA_DIR', str(default))).resolve(), allowed_student_networks=networks)
