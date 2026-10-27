#!/usr/bin/env bash
# Run as bench owner; the deployment orchestrator must drain existing workers.
set -Eeuo pipefail

if [[ $# -ne 2 ]]; then
    echo "Usage: bash deploy-migrate.sh BENCH_DIRECTORY SITE_NAME" >&2
    exit 2
fi

bench_directory=$(cd -- "$1" && pwd -P)
site=$2
if [[ ! "$site" =~ ^[[:alnum:]][[:alnum:]._-]*$ || "$site" == "all" ]]; then
    echo "Provide one concrete Frappe site name." >&2
    exit 2
fi
if [[ ! -f "$bench_directory/sites/$site/site_config.json" || ! -d "$bench_directory/apps/sr_hrms" ]]; then
    echo "The bench directory must contain this site and the sr_hrms app." >&2
    exit 2
fi

bench_executable=${HRMS_BENCH_BIN:-$(command -v bench)}
if [[ ! -x "$bench_executable" ]]; then
    echo "Cannot find an executable bench command." >&2
    exit 2
fi
command -v flock >/dev/null
cd -- "$bench_directory"
# Serialize migrations/builds across sites sharing this bench.
exec 9>"$bench_directory/.hrms-deploy.lock"
if ! flock -n 9; then
    echo "Another HRMS deployment is already running in this bench." >&2
    exit 1
fi

trap 'echo "HRMS deployment failed. Do not resume traffic/workers; inspect the failed step and retain the backup." >&2' ERR

# Validate the Python checkout before touching site state. Shared development
# environments can otherwise report success while running an older release.
release_kwargs=$("$bench_directory/env/bin/python" -c 'import json,sys; print(json.dumps({"expected_app_path":sys.argv[1]}))' "$bench_directory/apps/sr_hrms/sr_hrms")
"$bench_executable" --site "$site" execute sr_hrms.setup.deployment_migration.verify_release --kwargs "$release_kwargs"

echo "Enabling maintenance mode and pausing scheduler for $site..."
"$bench_executable" --site "$site" set-maintenance-mode on
"$bench_executable" --site "$site" set-config pause_scheduler 1 --parse
# Existing jobs/requests are not terminated by maintenance mode. The external
# deployment must drain them; never kill arbitrary database sessions here.
echo "Backing up $site before native HRMS migration..."
"$bench_executable" --site "$site" backup --with-files
echo "Migrating $site..."
"$bench_executable" --site "$site" migrate
"$bench_executable" build --app sr_hrms
"$bench_executable" --site "$site" clear-cache
"$bench_executable" --site "$site" execute sr_hrms.setup.deployment_migration.verify
echo "HRMS migration and verification succeeded for $site."
echo "Maintenance remains ON and scheduler paused until the deployment orchestrator completes service rollout."
echo "Restart/recreate backend and worker processes from this release before resuming traffic; restarting Redis alone does not load Python changes."
