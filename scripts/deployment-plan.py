"""Conservative release planning; no Frappe import or database writes.

Only an explicitly verified rollout advances the baseline. A pending/failed
deployment always forces full reconciliation on the next attempt.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def git(path, *args):
    return subprocess.check_output(['git', '-C', str(path), *args], stderr=subprocess.DEVNULL).decode().strip()


def snapshot(bench):
    apps = {}
    for path in sorted((bench / 'apps').iterdir()):
        if not path.is_dir():
            continue
        if Path(git(path, 'rev-parse', '--show-toplevel')).resolve() != path.resolve():
            raise ValueError('App is not a standalone Git checkout')
        if git(path, 'status', '--porcelain', '--untracked-files=normal'):
            raise ValueError('Uncommitted app changes')
        apps[path.name] = git(path, 'rev-parse', 'HEAD')
    if 'sr_hrms' not in apps:
        raise ValueError('HRMS checkout missing')
    # Other installed dependency/environment changes also invalidate fast paths.
    # pip freeze embeds editable Git commit IDs, which would make every HRMS
    # commit look like a dependency change. App commits are tracked above.
    packages = subprocess.check_output([
        str(bench / 'env/bin/python'), '-c',
        'import importlib.metadata as m,json; print(json.dumps(sorted((d.metadata.get("Name", ""), d.version) for d in m.distributions())))'
    ], stderr=subprocess.DEVNULL)
    return {'apps': apps, 'packages': hashlib.sha256(packages).hexdigest()}


def classify(paths):
    build = False
    for path in paths:
        if path.startswith('sr_hrms/public/') and Path(path).suffix in ('.js', '.mjs', '.css', '.svg', '.png', '.jpeg', '.jpg', '.woff', '.woff2'):
            build = True
        elif path.startswith(('sr_hrms/services/', 'sr_hrms/api/', 'sr_hrms/access/')) and path.endswith('.py'):
            # Services may also be called by migration hooks. Unknown execution
            # dependencies require full migration; opt in only to known runtime areas.
            if path.startswith(('sr_hrms/access/', 'sr_hrms/api/')) or path in {
                'sr_hrms/services/appointments.py', 'sr_hrms/services/assets.py',
                'sr_hrms/services/clearance.py', 'sr_hrms/services/clearance_links.py',
                'sr_hrms/services/employee_requests.py', 'sr_hrms/services/exit_completion.py',
                'sr_hrms/services/performance.py',
            }:
                continue
            return 'full'
        elif path.startswith('sr_hrms/tests/'):
            continue
        else:
            return 'full'
    return 'frontend' if build else 'runtime'


def plan(bench, state):
    baseline = state / 'success.json'
    pending = state / 'pending.json'
    mode, reason, current = 'full', 'No verified baseline', None
    try:
        current = snapshot(bench)
        if pending.exists():
            reason = 'Previous rollout was not verified'
        elif baseline.exists():
            old = json.loads(baseline.read_text())
            prior = old['snapshot']
            if old.get('version') != 1 or not prior:
                raise ValueError('Unknown baseline format')
            if current['packages'] != prior['packages'] or {k:v for k,v in current['apps'].items() if k != 'sr_hrms'} != {k:v for k,v in prior['apps'].items() if k != 'sr_hrms'}:
                reason = 'Bench apps or dependencies changed'
            else:
                repo = bench / 'apps/sr_hrms'
                base, head = prior['apps']['sr_hrms'], current['apps']['sr_hrms']
                git(repo, 'merge-base', '--is-ancestor', base, head)
                paths = git(repo, 'diff', '--name-only', '--no-renames', base, head).splitlines()
                mode = classify(paths)
                reason = 'Changes classified against verified release'
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError):
        reason = 'Checkout/baseline/environment cannot be verified'
    state.mkdir(parents=True, exist_ok=True)
    pending.write_text(json.dumps({'version': 1, 'snapshot': current, 'mode': mode, 'reason': reason}))
    print(mode)
    print(reason, file=sys.stderr)


def complete(bench, state):
    pending = state / 'pending.json'
    release = json.loads(pending.read_text())
    if not release['snapshot'] or snapshot(bench) != release['snapshot']:
        raise ValueError('Checkout changed or is unverified; no success baseline recorded')
    temporary = state / 'success.tmp'
    temporary.write_text(json.dumps(release))
    temporary.replace(state / 'success.json')
    pending.unlink()


if __name__ == '__main__':
    action, directory, site = sys.argv[1:]
    bench = Path(directory).resolve()
    if not site or Path(site).name != site or site in ('.', '..', 'all'):
        raise ValueError('Invalid site')
    state = bench / 'sites' / site / '.hrms-deploy'
    {'plan': plan, 'complete': complete}[action](bench, state)
