"""Local acceptance run against the five existing September test employees."""
import frappe
from frappe.utils import flt
from sr_hrms.services import employee_gateway


def run(reuse_existing=False):
    from sr_hrms.services.native_employee import require_local_admin
    require_local_admin()
    company = frappe.conf.hro_company
    names = ('Amit Local Test','Jagmohan Local Test','Amandeep Local Test','Harsh Local Test','Vishal Local Test')
    employees = frappe.get_all('Employee',filters={'company':company,'employee_name':['in',names]},
        fields=['name','employee_name','department'])
    assert len(employees)==5 and len({e.employee_name for e in employees})==5, 'Resolve the five test employee identities first.'
    departments = {e.department for e in employees}
    assert len(departments)==1 and None not in departments, 'Test payroll requires one explicit department filter.'
    expected_ids={e.name for e in employees}
    period=frappe.db.get_value('Attendance Period',{'company':company,'from_date':'2026-09-01','to_date':'2026-09-30','status':'Closed'},'name')
    assert period, 'Close the existing September attendance period through its normal workflow first.'
    cycles=frappe.get_all('Payroll Cycle',filters={'company':company,'from_date':'2026-09-01','to_date':'2026-09-30','status':'Open'},
        pluck='name',order_by='creation asc',limit_page_length=1)
    assert cycles, 'An open September payroll cycle is required.'
    previous=frappe.get_all('Payroll Entry',filters={'company':company,'start_date':'2026-09-01','end_date':'2026-09-30',
        'status':['not in',['Cancelled','Reversed']]},pluck='name')
    assert not previous or (reuse_existing and len(previous)==1), 'Review the existing September payroll before running acceptance again: '+','.join(previous)
    ledger_before={dt:frappe.db.count(dt) for dt in ('Leave Ledger Entry','Comp Off Ledger Entry')}
    if previous:
        entry=employee_gateway.get_doc('Payroll Entry',previous[0])
        assert entry.status=='Submitted' and entry.docstatus==1
        assert {row.employee for row in entry.employees}==expected_ids
        created=frappe.get_all('Salary Slip',filters={'payroll_entry':entry.name},pluck='name')
        count_before=frappe.db.count('Salary Slip',{'payroll_entry':entry.name})
        try:
            entry.generate_salary_slips()
        except frappe.ValidationError:
            pass
        assert frappe.db.count('Salary Slip',{'payroll_entry':entry.name})==count_before
    else:
        entry=employee_gateway.get_doc(dict(doctype='Payroll Entry',company=company,department=next(iter(departments)),
            payroll_period=cycles[0],start_date='2026-09-01',end_date='2026-09-30',payroll_type='Regular')).insert(ignore_permissions=True)
        assert set(entry.calculate_salary_days())==expected_ids
        created=entry.generate_salary_slips()
        assert entry.generate_salary_slips()==[], 'A replay must not duplicate payslips.'
    assert len(created)==5
    results=[]
    for name in created:
        slip=frappe.get_doc('Salary Slip',name)
        assert flt(slip.monthly_gross)==25000
        assert flt(slip.gross_pay)==25833.33 and flt(slip.total_deduction)==6000 and flt(slip.net_pay)==19833.33
        benefits=[r for r in slip.earnings if r.holiday_work_request]
        assert len(benefits)==1 and flt(benefits[0].amount)==833.33
        assert not any(r.leave_settlement for r in slip.earnings), 'Draft leave policy must not add encashment.'
        results.append(dict(name=name,employee=slip.employee,employee_name=slip.employee_name,
            base_salary=slip.monthly_gross,gross_pay=slip.gross_pay,deductions=slip.total_deduction,
            net_pay=slip.net_pay,holiday_extra=benefits[0].amount))
    if not previous:entry.submit_payroll()
    for row in results:
        slip=frappe.get_doc('Salary Slip',row['name'])
        assert slip.docstatus==1 and slip.status=='Submitted'
        html=frappe.get_print('Salary Slip',slip.name,print_format='HRMS Payslip HRO')
        assert slip.employee_name in html and '19,833.33' in html
    assert entry.docstatus==1 and entry.status=='Submitted'
    assert ledger_before=={dt:frappe.db.count(dt) for dt in ledger_before}, 'Payroll must not issue extra leave credits.'
    assert not frappe.get_all('DocType',filters={'name':['like','% HRO']},pluck='name')
    result=dict(passed=True,site=frappe.local.site,payroll_entry=entry.name,period='September 2026',
        employees=results,native_storage=True,duplicate_generation_blocked=True,leave_ledgers_unchanged=True,
        print_html_checked=True,payment_recorded=False)
    frappe.db.commit()
    return result
