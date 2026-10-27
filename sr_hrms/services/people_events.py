"""HR HRO events and annual birthdays; do not expose birth years or ages."""
import calendar
import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import getdate, get_datetime, today, add_days
from sr_hrms.single_company import company


def event_query(user=None):
    user = user or frappe.session.user
    if user == 'Administrator': return ''
    scope = '`tabPeople Event`.company = ' + frappe.db.escape(company())
    if 'HR HRO' not in frappe.get_roles(user) and 'Admin HRO' not in frappe.get_roles(user):
        scope += " AND `tabPeople Event`.audience = 'Everyone'"
    return scope


def event_permission(doc, user=None, ptype=None, **kwargs):
    user = user or frappe.session.user
    if user == 'Administrator': return True
    roles = frappe.get_roles(user)
    if doc.company != company(): return False
    if {'HR HRO', 'Admin HRO'} & set(roles):
        # DocPerm still controls available operations; this hook enforces scope
        # without imposing a second, different operational policy on HR.
        return True
    return ('Employee HRO' in roles and ptype in {'read', 'select'}
            and doc.audience == 'Everyone')


@frappe.whitelist()
def upcoming():
    if frappe.session.user == 'Guest': frappe.throw('Please sign in.', frappe.PermissionError)
    if not set(frappe.get_roles()) & {'Employee HRO','HR HRO','Admin HRO','System Manager'}:
        frappe.throw('Not permitted.', frappe.PermissionError)
    start, end = getdate(today()), getdate(add_days(today(),30))
    events = []
    for row in employee_gateway.get_list('People Event', filters={'company':company(),'cancelled':0,
            'starts_on':['between',[str(start)+' 00:00:00',str(end)+' 23:59:59']]},
            fields=['name','title','starts_on','details'],order_by='starts_on asc',limit_page_length=0):
        events.append(dict(kind='Event',name=row.name,title=row.title,date=str(getdate(row.starts_on)),details=row.details))
    people = employee_gateway.get_all('Employee HRO', filters={'company':company(),'status':['in',['Active','On Leave']]},
        fields=['full_name','date_of_birth','current_company_joining_date','last_working_date'])
    for person in people:
        if not person.date_of_birth: continue
        born = getdate(person.date_of_birth)
        for year in {start.year,end.year}:
            # Feb 29 birthdays appear on Feb 28 in non-leap years.
            day = born.replace(year=year,day=min(born.day,calendar.monthrange(year,born.month)[1]))
            if start <= day <= end and (not person.last_working_date or getdate(person.last_working_date)>=day) and getdate(person.current_company_joining_date)<=day:
                events.append(dict(kind='Birthday',title=person.full_name,date=str(day),details='Birthday'))
    return sorted(events,key=lambda r:(r['date'],r['title']))
