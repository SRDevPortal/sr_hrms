"""Explicit initial setup must not silently reprice historical transactions."""
from unittest.mock import patch
import frappe
from frappe.utils import get_first_day, add_months, today
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.initial_policy_setup import validate_initial_assignment


class TestInitialPolicySetup(FrappeTestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        self.company=create_company('InitialSetup')
        self.employee=create_employee(self.company,create_company_masters(self.company))
        self.start=get_first_day(add_months(today(),-1))
        leave=gateway.get_doc(dict(doctype='Leave Policy',company=self.company.name,policy_name='Initial test')).insert()
        self.policy=frappe.get_doc(dict(doctype='HR Policy Settings',company=self.company.name,
            policy_title='Initial test',effective_from=self.start,assignment_only=1,leave_policy=leave.name)).insert()
        gateway.get_doc(dict(doctype='Leave Policy Assignment',company=self.company.name,employee=self.employee.name,
            from_date=self.start,leave_policy=leave.name,status='Active')).insert()

    def assignment(self):
        return frappe.get_doc(dict(doctype='HR Policy Assignment',company=self.company.name,policy=self.policy.name,
            from_date=self.start,assignment_type='Policy Group',members=[dict(employee=self.employee.name)])).insert()

    def test_explicit_fresh_setup_and_default_past_date_rejection(self):
        with self.assertRaises(frappe.ValidationError):self.policy.activate_policy()
        self.policy.activate_policy(initial_setup=1)
        assignment=self.assignment()
        with self.assertRaises(frappe.ValidationError):assignment.activate_assignment()
        assignment.activate_assignment(initial_setup=1)
        self.assertEqual(assignment.status,'Active')
        from sr_hrms.services.policy_assignment import assigned_policy
        self.assertEqual(assigned_policy(self.company.name,self.employee.name,self.start).name,self.policy.name)

    def test_company_wide_backdating_remains_blocked(self):
        self.policy.assignment_only=0
        self.policy.save()
        with self.assertRaises(frappe.ValidationError):self.policy.activate_policy(initial_setup=1)

    def test_existing_attendance_blocks_assignment(self):
        gateway.get_doc(dict(doctype='Attendance',company=self.company.name,employee=self.employee.name,
            attendance_date=self.start,attendance_status='Present')).insert()
        self.policy.activate_policy(initial_setup=1)
        assignment=self.assignment()
        with self.assertRaisesRegex(frappe.ValidationError,'Attendance history'):
            assignment.activate_assignment(initial_setup=1)
        self.assertEqual(assignment.status,'Draft')

    def test_each_transaction_kind_blocks_initial_setup(self):
        original=frappe.db.exists
        for dt in ('Employee Checkin','Salary Slip','Leave Application','Leave Ledger Entry','Short Leave Request',
                   'Holiday Work Request','Early Departure Request','Attendance Regularization','Attendance Request',
                   'Overtime Approval','Comp Off Ledger Entry','Leave Monthly Settlement','Additional Salary'):
            with self.subTest(doctype=dt):
                def exists(doctype, filters=None, *args, **kwargs):
                    if doctype==dt and isinstance(filters,dict) and filters.get('employee')==self.employee.name:return 'history'
                    return original(doctype,filters,*args,**kwargs)
                with patch.object(frappe.db,'exists',side_effect=exists):
                    with self.assertRaisesRegex(frappe.ValidationError,dt+' history'):
                        validate_initial_assignment(self.company.name,[self.employee.name],self.start)

    def test_closed_period_blocks_initial_setup(self):
        period=frappe.get_doc(dict(doctype='Attendance Period',company=self.company.name,period_name='Initial setup guard',
            from_date=self.start,to_date=self.start)).insert()
        period.db_set('status','Closed')
        with self.assertRaisesRegex(frappe.ValidationError,'closed or closing'):
            validate_initial_assignment(self.company.name,[self.employee.name],self.start)
