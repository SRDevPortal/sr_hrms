"""Public portal links shared by HR email and in-app notifications."""
from urllib.parse import quote, urlsplit
import frappe
from frappe.utils import get_url


def public_url(path=''):
    configured = frappe.conf.get('host_name')
    base=str(configured or get_url()).rstrip('/')
    try:
        parsed=urlsplit(base)
        # Some proxies repeat the same Host value. Only collapse identical
        # authorities from the request fallback; never choose between hosts
        # or silently repair an explicitly configured public origin.
        if not configured and ',' in parsed.netloc:
            hosts = [host.strip() for host in parsed.netloc.split(',')]
            if hosts[0] and all(host == hosts[0] for host in hosts):
                parsed = parsed._replace(netloc=hosts[0])
                base = parsed.geturl().rstrip('/')
        parsed.port
    except ValueError:
        frappe.throw('Configure a valid public HRMS URL.')
    if (parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ('', '/') or parsed.query or parsed.fragment
            or any(c.isspace() or c in ',\\' for c in parsed.netloc)):
        frappe.throw('Configure a valid public HRMS URL.')
    if path and (not path.startswith('/') or path.startswith('//')):
        frappe.throw('Invalid portal path.')
    return base+path


def record_path(doctype,name):
    routes={'HR Employee Request':('employee-requests','request'),
        'Employee Performance Case':('warnings-pip','case'),
        'Employee Appointment Letter':('appointment-letters','letter'),
        'HR Clearance Case':('exit-clearance','case')}
    if doctype in routes:
        page,key=routes[doctype]
        return '/app/'+page+'?'+key+'='+quote(name,safe='')
    return '/app/'+frappe.scrub(doctype).replace('_','-')+'/'+quote(name,safe='')


def login_url(path):
    return public_url('/login?redirect-to='+quote(path,safe=''))


def repair_notification_links():
    """Upgrade existing request notifications without resending any messages."""
    for row in frappe.get_all('Notification Log',filters={'document_type':'HR Employee Request'},fields=['name','document_name']):
        if row.document_name:
            frappe.db.set_value('Notification Log',row.name,'link',record_path('HR Employee Request',row.document_name),update_modified=False)
