"""Local-only transactional audit. Never use against a production site.

Uses the existing migration runner's commit/mail/queue suppression and rollback.
Selects single-company regression methods only; writes evidence outside the DB.
"""
import ast
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
BENCH = Path('/home/frappe/sr-integrated-bench')


def names():
    selected, excluded = [], []
    for group in ('attendance', 'leave', 'payroll', 'people', 'reports', 'access'):
        for path in (ROOT / 'sr_hrms/tests' / group).glob('test_*.py'):
            source = path.read_text()
            tree = ast.parse(source)
            for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
                setup = '\n'.join(ast.get_source_segment(source, n) or '' for n in cls.body
                                  if isinstance(n, ast.FunctionDef) and n.name in ('setUp', 'setUpClass'))
                for method in (n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name.startswith('test_')):
                    body = (ast.get_source_segment(source, method) or '') + setup
                    name = f'sr_hrms.tests.{group}.{path.stem}.{cls.name}.{method.name}'
                    # Conservative exclusion: fixtures that exercise more than one
                    # company, transfers, or shared-site account administration.
                    banned = ('other_company', 'company_b', 'company_a', 'second_company',
                              'cross_company', 'cross-company', 'recruit', 'create_company("Other',
                              'create_company("Second', 'company_transfer')
                    if (group == 'access' and path.stem != 'test_audit_single_company') or path.stem in ('test_transfer', 'test_payroll_demo', 'test_employee_login') or body.count('create_company(') > 1 or any(t.lower() in body.lower() for t in banned):
                        excluded.append(name)
                    else:
                        selected.append(name)
    return selected, excluded


if __name__ == '__main__':
    os.chdir(BENCH / 'sites')
    import frappe
    frappe.init(site='sr-hro-test.local', sites_path=str(BENCH / 'sites'))
    frappe.connect()
    frappe.set_user('Administrator')
    output = Path(os.environ.get('HRMS_AUDIT_EVIDENCE', str(ROOT / 'docs/hrms_audit/evidence'))) / os.environ.get('HRMS_AUDIT_RESULT', 'local_run.json')
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        if sys.argv[1:] == ['preflight']:
            print(json.dumps(dict(site=frappe.local.site, apps=frappe.get_installed_apps(),
                                  app_source=frappe.get_app_path('sr_hrms'),
                                  employees=frappe.db.count('Employee'),
                                  configured_company=bool(frappe.conf.hro_company),
                                  allow_tests=frappe.conf.allow_tests)))
        else:
            selected, excluded = names()
            if sys.argv[1:]:
                selected = [name for name in selected if any(key in name for key in sys.argv[1:])]
            print('Selected tests:', len(selected), flush=True)
            from sr_hrms.setup import run_local_migration_tests as runner
            records = []
            class AuditResult(runner.Result):
                def addSuccess(self, test):
                    super().addSuccess(test)
                    records.append(dict(test=str(test), status='PASS'))
                    output.with_name('local_progress.json').write_text(json.dumps(records, indent=2))
                def addFailure(self, test, err):
                    super().addFailure(test, err)
                    records.append(dict(test=str(test), status='FAIL', evidence=self._exc_info_to_string(err, test)))
                def addError(self, test, err):
                    super().addError(test, err)
                    records.append(dict(test=str(test), status='FAIL', evidence=self._exc_info_to_string(err, test)))
                def addSkip(self, test, reason):
                    super().addSkip(test, reason)
                    records.append(dict(test=str(test), status='NOT_RUN', evidence=reason))
            runner.Result = AuditResult
            before = {dt: frappe.db.count(dt) for dt in ('Employee', 'Company', 'Salary Slip', 'Leave Ledger Entry')}
            result = runner.run(names=selected)
            after = {dt: frappe.db.count(dt) for dt in before}
            output.write_text(json.dumps(dict(result=result, records=records, excluded=excluded,
                                             counts_before=before, counts_after=after), indent=2))
            print(json.dumps(dict(result=result, counts_unchanged=before == after)))
            if not result['passed'] or before != after:
                raise SystemExit(1)
    finally:
        frappe.db.rollback()
        frappe.destroy()
