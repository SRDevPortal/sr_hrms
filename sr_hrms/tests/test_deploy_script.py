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

    def test_runs_backup_migration_build_and_verification_in_order(self):
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls()[1:], [
            ["--site", "example.test", "set-maintenance-mode", "on"],
            ["--site", "example.test", "set-config", "pause_scheduler", "1", "--parse"],
            ["--site", "example.test", "backup", "--with-files"],
            ["--site", "example.test", "migrate"],
            ["build", "--app", "sr_hrms"],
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
