"""Exercise old employee payloads against the real native controller and table."""
import frappe
from unittest.mock import patch
from sr_hrms.services import employee_repository as repository
from sr_hrms.services.native_employee import require_local_admin
from sr_hrms.setup.native_employee_test_fixtures import employment_masters


def run():
    require_local_admin()
    company=frappe.conf.sr_hrms_company
    before=frappe.db.count('Employee HRO')
    checks=[]
    name=None
    try:
        with patch.object(frappe,'enqueue'),patch.object(frappe,'sendmail'):
            _, links=employment_masters(company)
            values=dict(doctype='Employee',employee_code='REPO-'+frappe.generate_hash(length=8),
                company=company,first_name='Repository',last_name='Integration',status='Active',
                date_of_birth='1990-01-01',gender='Male',current_company_joining_date='2026-09-01',
                department=links[('Department','ui-department')],designation=links[('Designation','ui-designation')],
                employment_type=links[('Employment Type','ui-employment')],
                education=[dict(qualification='Test degree',institution='Test school',from_year=2008,to_year=2012)])
            doc=repository.get_doc(values).insert()
            name=doc.name
            assert frappe.db.exists('Employee',name)
            assert frappe.db.count('Employee HRO')==before
            assert frappe.get_doc('Employee',name).education[0].school_univ=='Test school'
            checks.append('legacy_payload_writes_native_employee_and_native_education')
            assert repository.get_value(name,['full_name','employee_code'],as_dict=True)==dict(full_name='Repository Integration',employee_code=values['employee_code'].upper())
            rows=repository.get_all(filters={'name':name,'status':'Active'},fields=['name','full_name','employee_code'],order_by='full_name desc')
            assert len(rows)==1 and rows[0].full_name=='Repository Integration'
            checks.append('filters_selects_ordering_use_native_columns_with_existing_api_keys')
            doc.status='On Leave';doc.save()
            assert repository.get_doc(name).status=='On Leave'
            assert frappe.db.get_value('Employee',name,'status')=='Active'
            checks.append('custom_status_keeps_native_employment_active')
            doc.first_name='Updated';doc.save()
            assert repository.get_doc(name).full_name=='Updated Integration'
            checks.append('updates_use_native_validation_and_employee_name_derivation')
            frappe.set_user('Guest')
            try:repository.get_list(filters={'name':name})
            except frappe.PermissionError:checks.append('native_list_permissions_preserved')
            else:raise AssertionError('Guest could list native employees')
    finally:
        frappe.set_user('Administrator');frappe.db.rollback();frappe.clear_cache()
    assert not frappe.db.exists('Employee',name)
    return dict(passed=len(checks),checks=checks,rollback_verified=True,ui_cutover=False)
