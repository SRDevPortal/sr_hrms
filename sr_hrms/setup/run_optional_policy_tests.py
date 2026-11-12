"""Run optional-policy regressions on a local test site, rolling back fixtures.

bench --site <local-test-site> execute sr_hrms.setup.run_optional_policy_tests.run
Legacy fixtures create employees without login accounts. Their invitation hook
is isolated here; this suite does not test onboarding or send real email.
"""
from unittest.mock import patch


def run(failfast=False):
    from sr_hrms.setup.run_local_migration_tests import run as run_local
    names = [
        'sr_hrms.tests.test_policy_math',
        'sr_hrms.tests.leave.test_comp_off_credit_mode.TestCompOffCreditMode',
        'sr_hrms.tests.leave.test_comp_off_journey.TestCompOffJourney',
        'sr_hrms.tests.leave.test_role_flow_edges.TestRoleFlowEdges',
        'sr_hrms.tests.leave.test_comp_off_adversarial.TestCompOffAdversarial',
        'sr_hrms.tests.leave.test_comp_off_edges',
        'sr_hrms.tests.leave.test_eternity_thresholds.TestEternityThresholds',
        'sr_hrms.tests.leave.test_eternity_scenarios.TestEternityScenarios',
        'sr_hrms.tests.leave.test_optional_policies.TestOptionalPolicies',
        'sr_hrms.tests.leave.test_policy_settlement.TestPolicySettlement',
        'sr_hrms.tests.leave.test_configurable_benefits.TestConfigurableBenefits',
        'sr_hrms.tests.attendance.test_attendance.TestAttendance',
        'sr_hrms.tests.payroll.test_configurable_payroll',
        'sr_hrms.tests.payroll.test_optional_overtime.TestOptionalOvertime',
        'sr_hrms.tests.leave.test_leave_automation',
        'sr_hrms.tests.attendance.test_manual_attendance',
        'sr_hrms.tests.attendance.test_regularization_safety',
        'sr_hrms.tests.access.test_permissions',
    ]
    with patch('sr_hrms.services.employee_activation.invite_on_activation'):
        return run_local(names=names, failfast=failfast)
