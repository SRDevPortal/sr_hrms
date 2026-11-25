"""Run on a disposable, prepared native-HRMS fixture site, never production.

Usage: env/bin/python apps/sr_hrms/sr_hrms/tests/run_identity_suite.py
  --bench /path/to/bench --site fixture.local --disposable --report results.json
Requires the existing HR-EMP-00001 fixture and configured hro_company.
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bench', required=True)
    parser.add_argument('--site', required=True)
    parser.add_argument('--disposable', action='store_true', required=True)
    parser.add_argument('--report', required=True)
    parser.add_argument('--legacy-company-fixtures', action='store_true',
                        help='Isolate defaults for synthetic multi-company policy fixtures; run separately from identity suites.')
    parser.add_argument('tests', nargs='*')
    args = parser.parse_args()
    report = Path(args.report).resolve()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    os.chdir(Path(args.bench).resolve() / 'sites')
    import frappe
    frappe.init(site=args.site)
    frappe.connect()
    try:
        if not frappe.conf.get('hro_company') or not frappe.conf.get('sr_native_employee_backend') or not frappe.db.exists('Employee','HR-EMP-00001'):
            raise RuntimeError('Use a prepared disposable native-HRMS fixture site; required configuration/seed is missing.')
        from sr_hrms import hooks
        events = frappe.get_doc_hooks()
        for dt, handlers in hooks.doc_events.items():
            for event, values in handlers.items():
                values = [values] if isinstance(values, str) else values
                existing = events.setdefault(dt, {}).get(event, [])
                events[dt][event] = [v for v in existing if not v.startswith('sr_hrms.')] + values
        frappe.local.doc_events_hooks = events
        if args.legacy_company_fixtures:
            from sr_hrms.tests.shared.base import isolate_legacy_defaults
            isolate_legacy_defaults()
        names = args.tests or [
            'sr_hrms.tests.access.test_employee_identity.EmployeeIdentityTests',
            'sr_hrms.tests.access.test_employee_owned_access.EmployeeOwnedAccessTests',
            'sr_hrms.tests.access.test_shared_user_sync.SharedUserSyncTests',
            'sr_hrms.tests.access.test_shared_user_editing.SharedUserEditingTests',
            'sr_hrms.tests.access.test_user_notification_sync.UserNotificationIntegrationTests',
            'sr_hrms.tests.test_user_notification_sync.NotificationSyncTests',
            'sr_hrms.tests.test_employee_activation.ActivationTests',
        ]
        with ExitStack() as stack:
            for target in ('frappe.enqueue', 'frappe.core.doctype.user.user.throttle_user_creation',
                           'frappe.email.doctype.email_queue.email_queue.EmailQueue.send',
                           'sr_hrms.services.fast_email.ImmediateEmailQueue.send'):
                stack.enter_context(patch(target))
            for target in ('smtplib.SMTP', 'smtplib.SMTP_SSL'):
                stack.enter_context(patch(target, side_effect=AssertionError('Network mail forbidden in UAT')))
            result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(names))
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(dict(tests=result.testsRun, passed=result.wasSuccessful(),
            failures=[str(t) for t,_ in result.failures], errors=[str(t) for t,_ in result.errors],
            skipped=[str(t) for t,_ in result.skipped], suites=names,
            scope='Local automated integration/UAT; no live browser verification',
            email_transport='Blocked', fixtures='Database rolled back'), indent=2))
        return 0 if result.wasSuccessful() else 1
    finally:
        frappe.db.rollback()
        frappe.destroy()


if __name__ == '__main__':
    sys.exit(main())
