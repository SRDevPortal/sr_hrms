"""Inventory remaining legacy dependencies before switching the custom UI backend.

Read-only: candidates are not assertions of functional equivalence.
"""
import json
from pathlib import Path


def inventory(root):
    root = Path(root)
    schemas = {}
    for path in (root / 'sr_hrms' / 'doctype').glob('*/*.json'):
        doc = json.loads(path.read_text(encoding='utf-8'))
        if doc.get('doctype') == 'DocType' and doc.get('name', '').endswith(' HRO'):
            schemas[doc['name']] = doc
    refs = {name: [] for name in schemas}
    for folder in ['api', 'services', 'access', 'public', 'sr_hrms/page', 'sr_hrms/report']:
        for path in (root / folder).rglob('*'):
            if not path.is_file() or path.suffix not in {'.py', '.js', '.json'}:
                continue
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                for name in schemas:
                    if name in line or name.lower().replace(' ', '-') in line:
                        refs[name].append({'file': path.relative_to(root).as_posix(), 'line': number})
    links = []
    for name, doc in schemas.items():
        for field in doc.get('fields', []):
            if field.get('options') in schemas:
                links.append({'source': name, 'field': field['fieldname'], 'target': field['options'], 'type': field['fieldtype']})
    return {'cutover_complete': False, 'legacy_doctypes': len(schemas),
            'runtime_references': refs, 'legacy_links': links,
            'release_requirements': ['All active UI saves target native records',
                'Native roles preserve company-scoped permissions',
                'Attendance, leave and payroll use the same employee identities',
                'Monthly earned leave and extra pay pass integration tests',
                'Existing URLs and custom layouts remain usable',
                'No active legacy jobs or writes before retirement']}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    result = inventory(args.root)
    Path(args.output).write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'legacy_doctypes': result['legacy_doctypes'],
                      'legacy_links': len(result['legacy_links']),
                      'reference_locations': sum(map(len, result['runtime_references'].values()))}))
