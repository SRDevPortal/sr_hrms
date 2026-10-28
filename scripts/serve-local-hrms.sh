#!/usr/bin/env bash
# Usage: scripts/serve-local-hrms.sh /path/to/bench site.local [port]
# Development server only; production continues through deploy-migrate.sh.
set -euo pipefail
if [[ $# -lt 2 || $# -gt 3 ]]; then
    echo "Usage: $0 BENCH_DIRECTORY SITE [PORT]" >&2
    exit 2
fi
bench_directory=$(cd -- "$1" && pwd -P)
site=$2
port=${3:-8022}
if [[ ! "$site" =~ ^[a-zA-Z0-9._-]+$ || ! "$port" =~ ^[0-9]+$ ]]; then
    echo 'Invalid site name or port.' >&2
    exit 2
fi
if [[ ! -d "$bench_directory/sites/$site" || ! -d "$bench_directory/apps/sr_hrms/sr_hrms" ]]; then
    echo 'The requested site and HRMS checkout must exist in this bench.' >&2
    exit 2
fi
export FRAPPE_BENCH_ROOT="$bench_directory"
export PYTHONPATH="$bench_directory/apps/sr_hrms${PYTHONPATH:+:$PYTHONPATH}"
cd -- "$bench_directory"
kwargs=$("$bench_directory/env/bin/python" -c 'import json,sys;print(json.dumps({"expected_app_path":sys.argv[1]}))' "$bench_directory/apps/sr_hrms/sr_hrms")
bench --site "$site" execute sr_hrms.setup.deployment_migration.verify_release --kwargs "$kwargs"
exec bench --site "$site" serve --port "$port" --noreload
