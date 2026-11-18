"""Exercise the deployment entry point without a real database or server."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipIf(os.name == "nt", "The deployment entry point runs on Linux")
class DeployScriptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bench = self.root / "bench with spaces"
        (self.bench / "sites/example.test").mkdir(parents=True)
        (self.bench / "sites/example.test/site_config.json").write_text("{}")
        (self.bench / "apps/sr_hrms").mkdir(parents=True)
        (self.bench / "env/bin").mkdir(parents=True)
        (self.bench / "env/bin/python").symlink_to(sys.executable)
        self.log = self.root / "calls.jsonl"
        fake = self.root / "bench"
        fake.write_text("#!/usr/bin/env python3\n"
                        "import json, os, sys\n"
                        "with open(os.environ['CALL_LOG'], 'a') as out: out.write(json.dumps(sys.argv[1:])+'\\n')\n"
                        "if os.environ.get('FAIL_STEP') in sys.argv[1:]: sys.exit(7)\n")
        fake.chmod(0o700)
        self.env = dict(os.environ, HRMS_BENCH_BIN=str(fake), CALL_LOG=str(self.log))
        self.script = Path(__file__).resolve().parents[2] / "scripts/deploy-migrate.sh"

    def run_deploy(self, site="example.test"):
        return subprocess.run(["bash", str(self.script), str(self.bench), site],
                              env=self.env, capture_output=True, text=True)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.bench / 'apps/sr_hrms'), *args], stderr=subprocess.DEVNULL).decode().strip()

    def revision(self, path, value='content'):
        file = self.bench / 'apps/sr_hrms' / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value)
        self.git('add', '.')
        self.git('commit', '-m', 'fixture')

    def verified_baseline(self):
        self.git('init')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'user.name', 'Fixture')
        self.revision('sr_hrms/hooks.py')
        verifier = self.root / 'verify-rollout'
        verifier.write_text('#!/bin/sh\nexit "${ROLLOUT_FAILURE:-0}"\n')
        verifier.chmod(0o700)
        self.env['HRMS_ROLLOUT_VERIFY'] = str(verifier)
        self.env['HRMS_INCREMENTAL'] = '1'
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.state = self.bench / 'sites/example.test/.hrms-deploy'
        self.assertTrue((self.state / 'success.json').exists())
        self.assertFalse((self.state / 'pending.json').exists())
        self.log.unlink()

    def test_runtime_update_skips_migrate_and_build_after_verified_rollout(self):
        self.verified_baseline()
        self.revision('sr_hrms/api/example.py')
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any('migrate' in c or 'build' in c for c in self.calls()))
        self.assertTrue(any('backup' in c for c in self.calls()))
        self.assertIn('step=rollout', (self.state / 'timings.log').read_text())

    def test_frontend_update_builds_without_migration(self):
        self.verified_baseline()
        self.revision('sr_hrms/public/js/example.js')
        self.assertEqual(self.run_deploy().returncode, 0)
        self.assertTrue(any('build' in c for c in self.calls()))
        self.assertFalse(any('migrate' in c for c in self.calls()))

    def test_asset_verification_failure_blocks_success_baseline(self):
        self.verified_baseline()
        before = (self.state / 'success.json').read_bytes()
        self.revision('sr_hrms/public/js/example.js')
        self.env['FAIL_STEP'] = 'sr_hrms.setup.ui_release.verify'
        self.assertEqual(self.run_deploy().returncode, 7)
        self.assertEqual((self.state / 'success.json').read_bytes(), before)
        self.assertTrue((self.state / 'pending.json').exists())

    def test_schema_hooks_unknown_and_dependency_changes_force_full(self):
        self.verified_baseline()
        for path in ('sr_hrms/sr_hrms/doctype/example/example.json', 'sr_hrms/hooks.py', 'requirements.txt', 'unknown.txt', 'sr_hrms/services/letterheads.py'):
            self.revision(path, 'updated')
            self.log.unlink(missing_ok=True)
            self.assertEqual(self.run_deploy().returncode, 0)
            self.assertTrue(any('migrate' in c for c in self.calls()), path)
            self.assertTrue(any('build' in c for c in self.calls()), path)

    def test_failed_rollout_keeps_baseline_and_retry_forces_full(self):
        self.verified_baseline()
        before = (self.state / 'success.json').read_bytes()
        self.revision('sr_hrms/api/example.py')
        self.env['ROLLOUT_FAILURE'] = '9'
        self.assertEqual(self.run_deploy().returncode, 9)
        self.assertEqual((self.state / 'success.json').read_bytes(), before)
        self.assertTrue((self.state / 'pending.json').exists())
        del self.env['ROLLOUT_FAILURE']
        self.log.unlink()
        self.assertEqual(self.run_deploy().returncode, 0)
        self.assertTrue(any('migrate' in c for c in self.calls()))

    def test_missing_verifier_does_not_advance_baseline(self):
        self.verified_baseline()
        before = (self.state / 'success.json').read_bytes()
        del self.env['HRMS_ROLLOUT_VERIFY']
        self.revision('sr_hrms/api/example.py')
        self.assertEqual(self.run_deploy().returncode, 0)
        self.assertEqual((self.state / 'success.json').read_bytes(), before)
        self.assertTrue((self.state / 'pending.json').exists())

    def test_dirty_checkout_cannot_be_marked_verified(self):
        self.verified_baseline()
        before = (self.state / 'success.json').read_bytes()
        (self.bench / 'apps/sr_hrms/uncommitted.py').write_text('changed')
        self.assertNotEqual(self.run_deploy().returncode, 0)
        self.assertTrue(any('migrate' in c for c in self.calls()))
        self.assertEqual((self.state / 'success.json').read_bytes(), before)

    def test_force_full_overrides_runtime_classification(self):
        self.verified_baseline()
        self.revision('sr_hrms/api/example.py')
        self.env['HRMS_FORCE_FULL'] = '1'
        self.assertEqual(self.run_deploy().returncode, 0)
        self.assertTrue(any('migrate' in c for c in self.calls()))

    def test_corrupt_baseline_falls_back_to_full(self):
        self.verified_baseline()
        (self.state / 'success.json').write_text('invalid json')
        self.assertEqual(self.run_deploy().returncode, 0)
        self.assertTrue(any('migrate' in c for c in self.calls()))

    def test_business_logic_only_update_skips_migration(self):
        self.verified_baseline()
        self.revision('sr_hrms/services/clearance.py')
        self.assertEqual(self.run_deploy().returncode, 0)
        self.assertFalse(any('migrate' in c or 'build' in c for c in self.calls()))

    def test_production_default_retains_full_migration_and_build(self):
        self.verified_baseline()
        self.revision('sr_hrms/api/example.py')
        del self.env['HRMS_INCREMENTAL']
        self.assertEqual(self.run_deploy().returncode, 0)
        self.assertTrue(any('migrate' in c for c in self.calls()))
        self.assertTrue(any('build' in c for c in self.calls()))

    def test_invalid_verifier_stops_before_site_changes(self):
        self.env['HRMS_ROLLOUT_VERIFY'] = str(self.root / 'missing')
        self.assertNotEqual(self.run_deploy().returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_changed_checkout_during_rollout_cannot_advance_baseline(self):
        self.verified_baseline()
        before = (self.state / 'success.json').read_bytes()
        self.revision('sr_hrms/api/example.py')
        Path(self.env['HRMS_ROLLOUT_VERIFY']).write_text('#!/bin/sh\ntouch "$1/apps/sr_hrms/unexpected.py"\n')
        self.assertNotEqual(self.run_deploy().returncode, 0)
        self.assertEqual((self.state / 'success.json').read_bytes(), before)

    def test_another_bench_app_change_forces_full(self):
        self.verified_baseline()
        other = self.bench / 'apps/another_app'
        other.mkdir()
        subprocess.run(['git', 'init', str(other)], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(other), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '--allow-empty', '-m', 'fixture'], check=True, capture_output=True)
        self.assertEqual(self.run_deploy().returncode, 0)
        self.assertTrue(any('migrate' in c for c in self.calls()))

    def test_verification_failure_keeps_previous_baseline(self):
        self.verified_baseline()
        before = (self.state / 'success.json').read_bytes()
        self.revision('sr_hrms/api/example.py')
        self.env['FAIL_STEP'] = 'clear-cache'
        self.assertEqual(self.run_deploy().returncode, 7)
        self.assertEqual((self.state / 'success.json').read_bytes(), before)

    def test_runs_backup_migration_build_and_verification_in_order(self):
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls()[1:], [
            ["--site", "example.test", "set-maintenance-mode", "on"],
            ["--site", "example.test", "set-config", "pause_scheduler", "1", "--parse"],
            ["--site", "example.test", "backup", "--with-files"],
            ["--site", "example.test", "migrate"],
            ["build", "--app", "sr_hrms"],
            ["--site", "example.test", "execute", "sr_hrms.setup.ui_release.verify"],
            ["--site", "example.test", "clear-cache"],
            ["--site", "example.test", "execute", "sr_hrms.setup.deployment_migration.verify"],
        ])

    def test_maintenance_or_scheduler_failure_prevents_backup(self):
        for step in ("set-maintenance-mode", "set-config"):
            self.log.unlink(missing_ok=True)
            self.env["FAIL_STEP"] = step
            self.assertEqual(self.run_deploy().returncode, 7)
            self.assertFalse(any("backup" in call for call in self.calls()))

    def test_backup_failure_prevents_migration(self):
        self.env["FAIL_STEP"] = "backup"
        self.assertEqual(self.run_deploy().returncode, 7)
        self.assertEqual(len(self.calls()), 4)

    def test_migration_failure_prevents_build_and_success(self):
        self.env["FAIL_STEP"] = "migrate"
        result = self.run_deploy()
        self.assertEqual(result.returncode, 7)
        self.assertEqual(len(self.calls()), 5)
        self.assertNotIn("succeeded", result.stdout)

    def test_rejects_wildcards_traversal_and_missing_sites(self):
        for site in ("all", "../other", "missing.test"):
            self.assertNotEqual(self.run_deploy(site).returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_concurrent_deployment_is_rejected_before_backup(self):
        import fcntl
        with (self.bench / ".hrms-deploy.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertNotEqual(self.run_deploy().returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_wrong_checkout_prevents_maintenance_and_migration(self):
        self.env["FAIL_STEP"] = "execute"
        result = self.run_deploy()
        self.assertEqual(result.returncode, 7)
        self.assertNotIn("succeeded", result.stdout)
        self.assertEqual(len(self.calls()), 1)


if __name__ == "__main__":
    unittest.main()
