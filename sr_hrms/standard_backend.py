"""Native HRMS backend boundaries; legacy records are not rewritten."""
import json
from urllib.parse import unquote
import frappe


def check_dependencies():
    missing = {"erpnext", "hrms"} - set(frappe.get_installed_apps())
    if missing:
        frappe.throw("Install the required apps first: " + ", ".join(sorted(missing)))


def after_migrate():
    check_dependencies()
    # Old jobs can remain in the database until hook synchronization finishes.
    for name in frappe.get_all("Scheduled Job Type", filters={"method": ["like", "sr_hrms.%"]}, pluck="name"):
        frappe.db.set_value("Scheduled Job Type", name, "stopped", 1)


def guard_legacy_write(doc, method=None):
    if doc.doctype.endswith(" HRO") and not frappe.flags.in_migrate:
        frappe.throw("Legacy records are read-only. Use the standard HRMS document.", frappe.ValidationError)


def guard_legacy_api():
    command = frappe.form_dict.get("cmd") or ""
    request = getattr(frappe.local, "request", None)
    path = unquote(getattr(request, "path", ""))
    for prefix in ("/api/method/", "/api/v1/method/", "/api/v2/method/"):
        if path.startswith(prefix):
            command = path[len(prefix):]
            break
    allowed = {"sr_hrms.app_launcher.get_apps", "sr_hrms.api.standard_device.ingest_punches",
               "sr_hrms.api.device.ingest_punches", "sr_hrms.device_api.ingest_punches"}
    if command.startswith("sr_hrms.") and command not in allowed:
        frappe.throw("This legacy API is retired. Use standard HRMS screens and APIs.", frappe.ValidationError)
    if command in {"run_doc_method", "frappe.desk.form.run_method.run_method"}:
        docs = frappe.form_dict.get("docs")
        if isinstance(docs, str):
            docs = json.loads(docs)
        dt = (docs or {}).get("doctype") if isinstance(docs, dict) else frappe.form_dict.get("dt")
        if dt and dt.endswith(" HRO"):
            frappe.throw("Legacy document actions are retired. Use standard HRMS.", frappe.ValidationError)
