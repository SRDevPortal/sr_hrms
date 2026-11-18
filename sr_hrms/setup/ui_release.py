"""Read-only deployment check for the assets served by this bench."""
import json
from pathlib import Path
import frappe


def verify():
    public = (Path(frappe.get_app_path('sr_hrms')) / 'public').resolve()
    assets = Path(frappe.get_site_path('..', 'assets')).resolve()
    if (assets / 'sr_hrms').resolve() != public:
        frappe.throw('HRMS static assets point to a different release. Rebuild assets from the active bench checkout.')
    manifest = assets / 'assets.json'
    if not manifest.is_file():
        frappe.throw('Missing assets.json. Run bench build --app sr_hrms before resuming traffic.')
    url = json.loads(manifest.read_text()).get('sr_hrms.bundle.js', '')
    prefix = '/assets/sr_hrms/dist/'
    if not url.startswith(prefix) or '?' in url or '..' in url.split('/'):
        frappe.throw('HRMS compiled bundle is missing from assets.json. Run bench build --app sr_hrms.')
    bundle = (assets / url.removeprefix('/assets/')).resolve()
    if not bundle.is_relative_to(public) or not bundle.is_file() or bundle.stat().st_size == 0:
        frappe.throw('HRMS compiled bundle is missing or invalid. Rebuild assets before resuming traffic.')
    return {'asset_path': str(public), 'bundle': url}
