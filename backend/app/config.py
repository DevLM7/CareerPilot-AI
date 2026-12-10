import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
_base = Path(os.getenv("LOCALAPPDATA") or os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
DATA_DIR = Path(os.getenv("CAREERPILOT_DATA_DIR", str(_base / "CareerPilot-AI"))).expanduser().resolve()
FRONTEND_DIR = ROOT / "frontend" / "dist"
PUBLIC_ORIGIN = os.getenv("CAREERPILOT_ORIGIN", "http://127.0.0.1:8765").rstrip("/")
