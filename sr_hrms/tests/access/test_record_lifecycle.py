"""Real delete/archive APIs, rollback-only synthetic fixtures, no outbound email."""
import json
import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services import record_lifecycle as life
from sr_hrms.tests.access.test_employee_owned_access import EmployeeOwnedAccessTests


class RecordLifecycleTests(unittest.TestCase):
    setUpClass = classmethod(EmployeeOwnedAccessTests.setUpClass.__func__)
    tearDownClass = classmethod(EmployeeOwnedAccessTests.tearDownClass.__func__)
    setUp = EmployeeOwnedAccessTests.setUp
    tearDown = EmployeeOwnedAccessTests.tearDown

    def record(self, dt='Employee Performance Case', state='Draft', **kwargs):
        values=dict(doctype=dt,name='UAT-LIFE-'+frappe.generate_hash(length=12),company=frappe.conf.hro_company,
            employee=self.people['Employee'].name,status=state,kind='Warning',title='Synthetic retention test',
            details='{}',revision=1,documents='[]',delivery_status='Not Sent',custom_sr_managed=1,
            owner=self.people['Employee'].user_id)
        values.update(kwargs)
        doc=frappe.get_doc(values);doc.db_insert()
        frappe.db.set_value(dt,doc.name,'owner',values['owner'],update_modified=False)
        return frappe.get_doc(dt,doc.name)

    def actor(self, role='Admin'):
        frappe.set_user(self.people[role].user_id)

    def act(self, doc, action='Delete', **kw):
        return life.act(doc.doctype, doc.name, kw.get('modified',str(doc.modified)),action,kw.get('reason','Synthetic test reason'))

    def allow_hr(self, enabled=1):
        frappe.db.set_value('Company',frappe.conf.hro_company,'custom_sr_allow_hr_draft_delete',enabled)
        frappe.get_doc(dict(doctype='Draft Delete User',parent=frappe.conf.hro_company,parenttype='Company',
            parentfield='custom_sr_draft_delete_users',user=self.people['HR'].user_id)).db_insert()

    def test_admin_deletes_unused_warning_and_audit_survives(self):
        doc=self.record();self.actor();self.act(doc)
        self.assertFalse(frappe.db.exists(doc.doctype,doc.name))
        event=frappe.get_doc('Record Lifecycle Event',{'record_name':doc.name})
        self.assertEqual((event.actor,event.action,event.reason),(frappe.session.user,'Delete','Synthetic test reason'))

    def test_admin_deletes_unused_pip(self):
        doc=self.record(kind='PIP');self.actor();self.act(doc)
        self.assertFalse(frappe.db.exists(doc.doctype,doc.name))

    def test_admin_deletes_unsent_joining_retains_review_audit(self):
        doc=self.record('Joining Application')
        row=frappe.get_doc(dict(doctype='Joining Review Event',application=doc.name,action='Created',actor='Administrator'));row.db_insert()
        self.actor();self.act(doc)
        self.assertTrue(frappe.db.exists(row.doctype,row.name))

    def test_admin_deletes_sent_joining_with_audit(self):
        doc=self.record('Joining Application',delivery_status='Queued');self.actor()
        self.act(doc)
        self.assertTrue(frappe.db.exists('Record Lifecycle Event', {'record_name':doc.name,'action':'Delete'}))

    def test_admin_deletes_unissued_letter(self):
        doc=self.record('Employee Appointment Letter');self.actor();self.act(doc)
        self.assertFalse(frappe.db.exists(doc.doctype,doc.name))

    def test_admin_deletes_returned_draft_with_prior_submission_history(self):
        self.actor()
        for dt in ('Employee Appointment Letter','Employee Performance Case'):
            with self.subTest(doctype=dt):
                doc=self.record(dt,details=json.dumps({'history':[{'action':'Submit'},{'action':'Return'}]}))
                self.act(doc)
                self.assertTrue(frappe.db.exists('Record Lifecycle Event', {'record_name':doc.name}))

    def test_admin_deletes_non_submitted_published_statuses(self):
        self.actor()
        for state in ['Issued','Pending Approval','Approved','Active','Completed','Cancelled','Withdrawn','Acknowledged']:
            with self.subTest(state=state):
                doc=self.record(state=state)
                self.act(doc)
                self.assertFalse(frappe.db.exists(doc.doctype,doc.name))
                self.assertTrue(frappe.db.exists('Record Lifecycle Event', {'record_name':doc.name}))

    def test_hr_default_denied(self):
        doc=self.record();self.actor('HR')
        with self.assertRaises(frappe.PermissionError):self.act(doc)

    def test_selected_hr_can_delete_only_drafts(self):
        self.allow_hr();draft=self.record();issued=self.record(state='Issued');self.actor('HR')
        self.act(draft)
        with self.assertRaises(frappe.ValidationError):self.act(issued)

    def test_revoke_toggle_immediately_denies_selected_hr(self):
        self.allow_hr(enabled=0);doc=self.record();self.actor('HR')
        with self.assertRaises(frappe.PermissionError):self.act(doc)

    def test_admin_can_disable_grant_after_delegate_login_was_disabled(self):
        self.allow_hr();frappe.db.set_value('User',self.people['HR'].user_id,'enabled',0)
        self.actor();cfg=frappe.get_doc('Company',frappe.conf.hro_company)
        cfg.custom_sr_allow_hr_draft_delete=0;cfg.save()
        self.assertFalse(cfg.reload().custom_sr_allow_hr_draft_delete)

    def test_employee_cannot_delete_warning(self):
        doc=self.record();self.actor('Employee')
        with self.assertRaises(frappe.PermissionError):self.act(doc)

    def test_employee_can_delete_own_unsubmitted_request(self):
        doc=self.record('Attendance Request',request_type='Work From Home');self.actor('Employee');self.act(doc)
        self.assertFalse(frappe.db.exists(doc.doctype,doc.name))

    def test_all_self_service_draft_types(self):
        for dt in sorted(life.SELF_DRAFTS):
            with self.subTest(doctype=dt):
                frappe.set_user('Administrator')
                doc=self.record(dt,requested_by=self.people['Employee'].user_id,request_type='Work From Home')
                self.actor('Employee');self.act(doc)
                self.assertFalse(frappe.db.exists(dt,doc.name))

    def test_employee_cannot_delete_other_employee_draft(self):
        doc=self.record('Attendance Request',employee=self.people['HR'].name);self.actor('Employee')
        with self.assertRaises(frappe.PermissionError):self.act(doc)

    def test_reason_and_stale_token_required(self):
        doc=self.record();self.actor()
        for args in [dict(reason=''),dict(modified='old'),dict(modified=None),dict(modified='')]:
            with self.assertRaises(frappe.ValidationError):self.act(doc,**args)

    def test_cross_company_denied(self):
        doc=self.record(company='Another Company');self.actor()
        with self.assertRaises(frappe.PermissionError):self.act(doc)

    def test_direct_delete_cannot_bypass_endpoint_even_administrator(self):
        doc=self.record();frappe.set_user('Administrator')
        with self.assertRaises(frappe.PermissionError):frappe.delete_doc(doc.doctype,doc.name,ignore_permissions=True)

    def test_archive_restore_keeps_history_and_status(self):
        doc=self.record(state='Closed');self.actor();self.act(doc,'Archive')
        doc.reload();self.assertEqual(doc.status,'Closed');self.assertEqual(doc.custom_sr_archived,1)
        self.assertNotIn(doc.name,[r['name'] for r in life.overview(doc.doctype)['rows']])
        self.assertIn(doc.name,[r['name'] for r in life.overview(doc.doctype,archived=1)['rows']])
        self.act(doc,'Restore');doc.reload();self.assertEqual(doc.custom_sr_archived,0)
        self.assertEqual(frappe.db.count('Record Lifecycle Event',{'record_name':doc.name}),2)

    def test_active_record_cannot_be_archived(self):
        doc=self.record(state='Active');self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc,'Archive')

    def test_closed_loan_with_pending_cheque_return_cannot_be_archived(self):
        doc=self.record('HR Employee Request',state='Closed',kind='Loan',details=json.dumps({'security_cheque':{'number':'synthetic'}}));self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc,'Archive')

    def test_cancelled_loan_needs_employee_cheque_acknowledgement_before_archive(self):
        doc=self.record('HR Employee Request',state='Cancelled',kind='Loan',details=json.dumps({
            'security_cheque':{'number':'synthetic'},'cheque_return':{'date':'2026-11-25'}}));self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc,'Archive')

    def test_completed_clearance_with_pending_settlement_cannot_be_archived(self):
        separation=self.record('Employee Separation',state='Cleared')
        doc=self.record('HR Clearance Case',state='Completed',separation=separation.name);self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc,'Archive')

    def test_converted_joining_with_pending_onboarding_cannot_be_archived(self):
        doc=self.record('Joining Application',state='Converted');self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc,'Archive')

    def test_hr_can_archive_without_delete_grant(self):
        doc=self.record(state='Cancelled');self.actor('HR');self.act(doc,'Archive')
        self.assertEqual(doc.reload().custom_sr_archived,1)

    def test_archive_is_not_mutable_through_form(self):
        doc=self.record();doc.custom_sr_archived=1
        with self.assertRaises(frappe.PermissionError):life.protect_archive(doc)

    def test_audit_cannot_be_deleted_or_changed(self):
        doc=self.record();self.actor();self.act(doc)
        event=frappe.get_doc('Record Lifecycle Event',{'record_name':doc.name})
        with self.assertRaises(frappe.PermissionError):event.delete(ignore_permissions=True)
        event.reason='tamper'
        with self.assertRaises(frappe.PermissionError):event.save(ignore_permissions=True)

    def test_audit_failure_rolls_back_delete(self):
        doc=self.record();self.actor()
        with patch.object(life,'event',side_effect=RuntimeError('audit failed')):
            with self.assertRaises(RuntimeError):self.act(doc)
        self.assertTrue(frappe.db.exists(doc.doctype,doc.name))

    def test_audit_failure_rolls_back_archive(self):
        doc=self.record(state='Closed');self.actor()
        with patch.object(life,'event',side_effect=RuntimeError('audit failed')):
            with self.assertRaises(RuntimeError):self.act(doc,'Archive')
        self.assertFalse(doc.reload().custom_sr_archived)

    def test_employee_with_hr_history_cannot_be_deleted(self):
        self.record();doc=self.people['Employee'];self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc)

    def test_hr_cannot_grant_deletion_to_self(self):
        cfg=frappe.get_doc('Company',frappe.conf.hro_company);cfg.load_doc_before_save();cfg.custom_sr_allow_hr_draft_delete=1
        cfg.append('custom_sr_draft_delete_users',{'user':self.people['HR'].user_id});self.actor('HR')
        with self.assertRaises(frappe.PermissionError):life.validate_company(cfg)

    def test_guest_cannot_list(self):
        frappe.set_user('Guest')
        with self.assertRaises(frappe.PermissionError):life.overview()

    def test_unused_employee_deletes_without_deleting_login(self):
        doc=self.people['Employee'];login=doc.user_id;self.actor();self.act(doc)
        self.assertFalse(frappe.db.exists('Employee',doc.name))
        self.assertTrue(frappe.db.exists('User',login))

    def test_privileged_employee_must_be_demoted_before_deletion(self):
        doc=self.people['Admin2'];self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc)

    def test_submitted_draft_cannot_bypass_retention(self):
        doc=self.record(docstatus=1);self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc)

    def test_attachments_prevent_draft_deletion(self):
        doc=self.record();file=frappe.get_doc(dict(doctype='File',file_name='test.txt',file_url='/private/files/uat-retention.txt',
            is_private=1,attached_to_doctype=doc.doctype,attached_to_name=doc.name));file.db_insert();self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc)

    def test_archived_warning_is_hidden_from_workspace_but_readable_in_history(self):
        from sr_hrms.services import performance
        doc=self.record(state='Closed',details=json.dumps({'history':[{'action':'Issue'}]}));self.actor();self.act(doc,'Archive')
        self.assertNotIn(doc.name,[r['name'] for r in performance.overview()['rows']])
        self.assertEqual(performance.get(doc.name)['status'],'Closed')

    def test_disabled_unlinked_master_admin_only(self):
        doc=self.record('Department',department_name='UAT retention',disabled=1,is_group=0)
        self.allow_hr();self.actor('HR')
        with self.assertRaises(frappe.PermissionError):self.act(doc)
        self.actor();self.act(doc)
        self.assertFalse(frappe.db.exists(doc.doctype,doc.name))

    def test_admin_can_delete_unlinked_active_master(self):
        doc=self.record('Department',status=None,disabled=0,department_name='UAT retention',is_group=0);self.actor()
        self.act(doc)
        self.assertFalse(frappe.db.exists(doc.doctype,doc.name))

    def test_admin_must_cancel_submitted_record_before_delete(self):
        doc=self.record('Attendance',docstatus=1,attendance_status='Present');self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(doc)
        self.assertTrue(frappe.db.exists(doc.doctype,doc.name))

    def test_admin_deletes_cancelled_record_and_retains_status_in_audit(self):
        doc=self.record(state='Cancelled',docstatus=2);self.actor();self.act(doc)
        event=frappe.get_doc('Record Lifecycle Event',{'record_name':doc.name})
        self.assertEqual(event.record_status,'Cancelled')
        self.assertTrue(event.changed_at)

    def test_admin_cannot_delete_privileged_employee_profile(self):
        self.actor()
        self.assertFalse(life.deletable(self.people['HR']))
        self.assertFalse(life.deletable(self.people['Admin']))

    def self_permission(self, employee, user=None):
        permission=frappe.get_doc(dict(doctype='User Permission', user=user or employee.user_id,
            allow='Employee',for_value=employee.name,apply_to_all_doctypes=1))
        permission.db_insert()
        return permission

    def test_admin_employee_delete_cleans_self_permission_and_preserves_user(self):
        employee=self.people['Employee'];permission=self.self_permission(employee)
        before=frappe.get_doc('User',employee.user_id).as_dict();self.actor()
        self.act(employee)
        self.assertFalse(frappe.db.exists('Employee',employee.name))
        self.assertFalse(frappe.db.exists('User Permission',permission.name))
        after=frappe.get_doc('User',employee.user_id).as_dict()
        for field in ('enabled','email','roles','modified','hro_role'):
            self.assertEqual(before.get(field),after.get(field),field)
        for name in (employee.name,permission.name):
            self.assertTrue(frappe.db.exists('Record Lifecycle Event',{'record_name':name,'action':'Delete'}))

    def test_permission_cleanup_rolls_back_when_employee_has_history(self):
        employee=self.people['Employee'];permission=self.self_permission(employee)
        self.record();self.actor()
        with self.assertRaises(frappe.ValidationError):self.act(employee)
        self.assertTrue(frappe.db.exists('User Permission',permission.name))
        self.assertFalse(frappe.db.exists('Record Lifecycle Event',{'record_name':permission.name}))

    def test_permission_cleanup_rolls_back_when_audit_fails(self):
        employee=self.people['Employee'];permission=self.self_permission(employee);self.actor()
        with patch.object(life,'event',side_effect=RuntimeError('Audit unavailable')):
            with self.assertRaises(RuntimeError):self.act(employee)
        self.assertTrue(frappe.db.exists('Employee',employee.name))
        self.assertTrue(frappe.db.exists('User Permission',permission.name))

    def test_final_audit_failure_restores_employee_permission_and_cleanup_audit(self):
        employee=self.people['Employee'];permission=self.self_permission(employee);self.actor()
        original=life.event
        def audit(doc,action,reason):
            if doc.doctype=='Employee':raise RuntimeError('Final audit unavailable')
            return original(doc,action,reason)
        with patch.object(life,'event',side_effect=audit):
            with self.assertRaises(RuntimeError):self.act(employee)
        self.assertTrue(frappe.db.exists('Employee',employee.name))
        self.assertTrue(frappe.db.exists('User Permission',permission.name))
        self.assertFalse(frappe.db.exists('Record Lifecycle Event',{'record_name':permission.name}))

    def test_other_user_employee_permission_blocks_delete_and_is_retained(self):
        employee=self.people['Employee'];own=self.self_permission(employee)
        other=self.self_permission(employee,self.people['HR'].user_id);self.actor()
        with self.assertRaises(frappe.LinkExistsError):self.act(employee)
        for permission in (own,other):
            self.assertTrue(frappe.db.exists('User Permission',permission.name))

    def test_foreign_employee_permission_blocks_even_with_empty_dynamic_link_cache(self):
        employee=self.people['Employee']; own=self.self_permission(employee)
        other=self.self_permission(employee,self.people['HR'].user_id); self.actor()
        with patch('frappe.model.delete_doc.get_dynamic_link_map', return_value={}):
            with self.assertRaises(frappe.LinkExistsError): self.act(employee)
        self.assertTrue(frappe.db.exists('Employee',employee.name))
        self.assertTrue(frappe.db.exists('User Permission',own.name))
        self.assertTrue(frappe.db.exists('User Permission',other.name))

    def test_archived_admin_delete_has_audit(self):
        doc=self.record(state='Closed');self.actor();self.act(doc,'Archive');doc.reload()
        row=next(r for r in life.overview(doc.doctype,archived=1)['rows'] if r['name']==doc.name)
        self.assertIn('Delete',row['actions']);self.act(doc)
        self.assertEqual(frappe.db.count('Record Lifecycle Event',{'record_name':doc.name}),2)

    def test_payroll_recalculation_retains_controlled_deletion(self):
        doc=self.record('Salary Slip');self.actor()
        doc.flags.payroll_withdrawal=True
        life.delete_payroll_draft(doc,'Recalculate draft payroll')
        self.assertFalse(frappe.db.exists(doc.doctype,doc.name))
        self.assertTrue(frappe.db.exists('Record Lifecycle Event',{'record_name':doc.name,'action':'Payroll recalculation'}))

    def test_history_evidence_is_protected_even_for_admin(self):
        self.actor()
        with self.assertRaises(frappe.PermissionError): life.protect_evidence(frappe._dict(
            doctype='Leave Ledger Entry',company=frappe.conf.hro_company,custom_sr_managed=1))

    def test_other_apps_and_foreign_company_records_keep_native_behavior(self):
        self.assertFalse(life.managed(frappe._dict(doctype='Department',company='Another Company')))
        self.assertFalse(life.managed(frappe._dict(doctype='Attendance',company=frappe.conf.hro_company,custom_sr_managed=0)))
        life.protect_evidence(frappe._dict(doctype='Leave Ledger Entry',company=frappe.conf.hro_company,custom_sr_managed=0))

    def test_native_form_metadata_includes_retention_after_existing_list_script(self):
        from frappe.desk.form.meta import get_meta
        source=get_meta('Employee',cached=False).get('__list_js')
        self.assertIn('open_employee_file',source)
        self.assertIn('install_retention_filters',source)

    def test_admin_company_save_enables_delegate_and_selector_is_scoped(self):
        self.actor();cfg=frappe.get_doc('Company',frappe.conf.hro_company)
        cfg.custom_sr_allow_hr_draft_delete=1
        cfg.append('custom_sr_draft_delete_users',{'user':self.people['HR'].user_id})
        cfg.save()
        rows=life.hr_user_query('User','access-','name',0,50)
        self.assertIn(self.people['HR'].user_id,[r[0] for r in rows])
        self.assertNotIn(self.people['Employee'].user_id,[r[0] for r in rows])
        doc=self.record();self.actor('HR');self.act(doc)

    def test_every_available_type_has_company_and_archive_fields(self):
        self.actor()
        for dt in life.TYPES:
            if not frappe.db.exists('DocType', dt):
                continue
            with self.subTest(doctype=dt):
                meta = frappe.get_meta(dt)
                self.assertTrue(meta.has_field('company'), dt)
                self.assertTrue(meta.has_field('custom_sr_archived'), dt)
