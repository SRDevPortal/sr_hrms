#!/usr/bin/env bash
# Run as bench owner; the deployment orchestrator must drain existing workers.
set -Eeuo pipefail
script_directory=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)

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
# Optional executable supplied by the deployment platform. It MUST restart all
# backend/workers from this release and check HTTP/worker health; arguments are
# BENCH_DIRECTORY SITE_NAME. No shell command strings are evaluated.
if [[ -n "${HRMS_ROLLOUT_VERIFY:-}" && ! -x "$HRMS_ROLLOUT_VERIFY" ]]; then
    echo "HRMS_ROLLOUT_VERIFY must be an executable path." >&2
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
state_directory="$bench_directory/sites/$site/.hrms-deploy"
mkdir -p -- "$state_directory"
timing_log="$state_directory/timings.log"
run_step() {
    local label=$1 started=$SECONDS result=0
    shift
    "$@" || result=$?
    printf '%s step=%s seconds=%s exit=%s\n' "$(date -u +%FT%TZ)" "$label" "$((SECONDS-started))" "$result" >> "$timing_log"
    return "$result"
}
mode=$("$bench_directory/env/bin/python" "$script_directory/deployment-plan.py" plan "$bench_directory" "$site")
# Preserve the established production behavior until the deployment platform
# explicitly enables incremental mode after validating its rollout verifier.
if [[ "${HRMS_INCREMENTAL:-0}" != 1 ]]; then mode=full; fi
if [[ "${HRMS_FORCE_FULL:-0}" == 1 ]]; then mode=full; fi
echo "Deployment mode: $mode"

# Validate the Python checkout before touching site state. Shared development
# environments can otherwise report success while running an older release.
release_kwargs=$("$bench_directory/env/bin/python" -c 'import json,sys; print(json.dumps({"expected_app_path":sys.argv[1]}))' "$bench_directory/apps/sr_hrms/sr_hrms")
run_step checkout "$bench_executable" --site "$site" execute sr_hrms.setup.deployment_migration.verify_release --kwargs "$release_kwargs"

echo "Enabling maintenance mode and pausing scheduler for $site..."
"$bench_executable" --site "$site" set-maintenance-mode on
"$bench_executable" --site "$site" set-config pause_scheduler 1 --parse
# Existing jobs/requests are not terminated by maintenance mode. The external
# deployment must drain them; never kill arbitrary database sessions here.
echo "Backing up $site before native HRMS migration..."
run_step backup "$bench_executable" --site "$site" backup --with-files
echo "Applying required migration/build steps for $site..."
if [[ "$mode" == full ]]; then run_step migrate "$bench_executable" --site "$site" migrate; fi
if [[ "$mode" != runtime ]]; then run_step build "$bench_executable" build --app sr_hrms; fi
run_step assets "$bench_executable" --site "$site" execute sr_hrms.setup.ui_release.verify
run_step cache "$bench_executable" --site "$site" clear-cache
run_step verify "$bench_executable" --site "$site" execute sr_hrms.setup.deployment_migration.verify

if [[ -n "${HRMS_ROLLOUT_VERIFY:-}" ]]; then
    run_step rollout "$HRMS_ROLLOUT_VERIFY" "$bench_directory" "$site"
    run_step post_rollout "$bench_executable" --site "$site" execute sr_hrms.setup.deployment_migration.verify
    run_step post_rollout_assets "$bench_executable" --site "$site" execute sr_hrms.setup.ui_release.verify
    "$bench_directory/env/bin/python" "$script_directory/deployment-plan.py" complete "$bench_directory" "$site"
    echo "Verified release baseline recorded."
else
    echo "No rollout verifier supplied: baseline NOT advanced; next deployment will use full checks."
fi
echo "HRMS preparation and verification succeeded for $site ($mode)."
echo "Maintenance remains ON and scheduler paused until the deployment orchestrator completes service rollout."
echo "Restart/recreate backend and worker processes from this release before resuming traffic; restarting Redis alone does not load Python changes."
