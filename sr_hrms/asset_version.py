"""Content-addressed direct includes; Frappe owns compiled bundle URLs."""
from hashlib import sha256
from pathlib import Path


def asset_url(relative):
    path = Path(__file__).parent / "public" / relative
    version = sha256(path.read_bytes()).hexdigest()[:16]
    return f"/assets/sr_hrms/{relative}?v={version}"
