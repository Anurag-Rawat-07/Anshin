import os
from pathlib import Path

# Point keyword rules at the repo's data/ folder when running outside Docker.
os.environ.setdefault("DATA_DIR", str(Path(__file__).resolve().parents[3] / "data"))
