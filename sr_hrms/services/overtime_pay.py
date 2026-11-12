"""Price recorded OT with effective salary, rule and policy; retain dated evidence."""
import json
import frappe
from frappe.utils import getdate, flt
from sr_hrms.services import employee_gateway
from sr_hrms.services.payroll_rules import (approved_rule, approved_rule_segments, calculate_rule,
    ordered_rule_rows, expression_names, round_amount, RuleResult)


def uses_overtime(row, company, start, end):
    if row.get('rule_mode') != 'Approved Payroll Rule':
        return 'overtime_hours' in expression_names(row.get('formula'))
    rules=[s.rule for s in approved_rule_segments(company,row.salary_component,start,end)]
    flags=[bool(r.get('use_recorded_overtime') or 'overtime_hours' in expression_names(r.formula)) for r in rules]
    if any(flags) and not all(flags):
        frappe.throw('Use separate components when changing between overtime and ordinary earnings.')
    return any(flags)


def salary_context(structure, target, assignment, day, context, employee, settings):
    """Resolve salary-dependent components at the work date, without OT recursion."""
    from sr_hrms.services.payroll import component_monthly_amount
    from sr_hrms.services.company_pf import is_hra
    local=frappe._dict(context.copy())
    gross=flt(assignment.monthly_gross or assignment.base_salary)
    if assignment.get('salary_basis') == 'Annual CTC':
        from sr_hrms.services.payroll_ctc import resolve_monthly_gross
        gross=resolve_monthly_gross(assignment,day)
    local.update(base_salary=gross,monthly_gross=gross,
        annual_ctc=flt(assignment.annual_ctc or gross*12),basic=flt(assignment.get('monthly_basic_pay')),
        hra=0,gross=0,taxable_income=0,salary_proration_factor=1,calendar_proration_factor=1)
    for prior in ordered_rule_rows(structure.earnings,assignment.company,day):
        if prior.salary_component==target.salary_component:
            break
        if uses_overtime(prior,assignment.company,day,day):
            continue
        component=employee_gateway.get_doc('Salary Component',prior.salary_component)
        if prior.rule_mode == 'Approved Payroll Rule':
            rule=approved_rule(assignment.company,component.name,day)
            result=calculate_rule(rule,local,assignment,employee,day,day,settings)
            value=result.monthly_amount
            if result.affects_gross: local.gross+=value
        else:
            value=component_monthly_amount(prior,local,settings)
            local.gross+=value
        if component.is_basic: local.basic=value
        if is_hra(component): local.hra+=value
        if component.abbr and component.abbr.lower()!='hra': local[component.abbr.lower()]=value
    return local


def calculate(row, structure, assignments, context, employee, company, start, end, settings):
    from sr_hrms.services.policy_overtime import overtime_hours
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.holiday_benefits import work_event
    from sr_hrms.services.payroll import component_monthly_amount
    entries=overtime_hours(employee,company,start,end,_return_entries=True)
    groups={}
    is_rule=row.rule_mode=='Approved Payroll Rule'
    last_rule=approved_rule(company,row.salary_component,end) if is_rule else None
    if is_rule:
        from sr_hrms.services.payroll_rules import approved_variable_inputs
        if any(s.rule.get('use_recorded_overtime') for s in approved_rule_segments(company,row.salary_component,start,end)) and approved_variable_inputs(employee,row.salary_component,start,end):
            frappe.throw('Manual salary inputs overlap automatic OT for this component. Use a separate adjustment component.')
    for entry in entries:
        day=getdate(entry.date)
        segment=next((s for s in assignments if getdate(s.start)<=day<=getdate(s.end)),None)
        if not segment: frappe.throw('Salary assignment does not cover overtime date.')
        rule=approved_rule(company,row.salary_component,day) if is_rule else None
        if rule and rule.proration_method!='None': frappe.throw('OT rules must not be prorated again.')
        policy=policy_for(company,day,employee)
        event=work_event(employee,company,day)
        # Salary-component revisions also affect Basic-based hourly rates.
        versions=tuple(approved_rule(company,r.salary_component,day).name for r in structure.earnings
                       if r.rule_mode=='Approved Payroll Rule')
        key=(segment.assignment.name,rule.name if rule else None,versions,entry.policy,event,day.year,day.month)
        if key not in groups:
            groups[key]=dict(segment=segment,rule=rule,policy=policy,event=event,day=day,entries=[])
        groups[key]['entries'].append(entry)
    total=0
    evidence=[]
    results=[]
    for group in groups.values():
        segment,rule=group['segment'],group['rule']
        local=salary_context(structure,row,segment.assignment,group['day'],context,employee,settings)
        local.overtime_hours=sum(e.hours for e in group['entries'])
        details={}
        if rule:
            result=calculate_rule(rule,local,segment.assignment,employee,group['day'],group['day'],settings)
            amount=result.amount
            results.append(result)
            details=json.loads(result.snapshot)
        else:
            amount=component_monthly_amount(row,local,settings)
        if amount<0: frappe.throw('Overtime pay cannot be negative.')
        total+=amount
        evidence.append(dict(salary_assignment=segment.assignment.name,dates=[dict(date=e.date,hours=e.hours,
            attendance=e.attendance) for e in group['entries']],policy=group['policy'].name if group['policy'] else None,
            rule=rule.name if rule else None,hours=local.overtime_hours,monthly_gross=local.monthly_gross,
            annual_ctc=local.annual_ctc,basic=local.basic,amount=amount,
            effective_hourly_rate=amount/local.overtime_hours if local.overtime_hours else 0,
            payroll_month_days=local.get('payroll_month_days'),
            formula=(rule.overtime_rate_formula or rule.formula) if rule else row.formula,calculation=details))
    total=round_amount(total,last_rule.rounding_method if last_rule else 'Company Default',settings)
    explanation='Overtime by effective salary and policy: '+ '; '.join(
        f"{g['dates'][0]['date']}: {g['hours']:g} hours = {g['amount']:g}" for g in evidence)
    snapshot=json.dumps(dict(overtime_segments=evidence,amount=total),default=str,sort_keys=True)
    if last_rule:
        flags=('category','affects_gross','affects_net_pay','affects_ctc','affects_taxable_income')
        if any(any(getattr(r,f)!=getattr(results[0],f) for f in flags) for r in results[1:]):
            frappe.throw('OT accounting treatment cannot change within one payroll period.')
        result=RuleResult(total,total,explanation,snapshot,last_rule.category,bool(last_rule.affects_gross),
            bool(last_rule.affects_net_pay),bool(last_rule.affects_ctc),bool(last_rule.affects_taxable_income))
        return last_rule,result
    return None,frappe._dict(amount=total,monthly_amount=total,explanation=explanation,snapshot=snapshot)
