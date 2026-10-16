"""Frozen UI contracts remain test fixtures after their old DocTypes retire."""
import json
from pathlib import Path


def source_contracts():
    from sr_hrms.setup.standard_hrms_audit import schemas
    root = Path(__file__).resolve().parents[2]
    result = schemas(root / 'sr_hrms')
    for path in (root / 'setup/contracts').glob('*.json'):
        spec = json.loads(path.read_text(encoding='utf-8'))
        if spec.get('name') and 'fields' in spec:
            result.setdefault(spec['name'], spec)
    return result
