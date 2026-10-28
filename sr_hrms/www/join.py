no_cache = 1


def get_context(context):
    context.no_cache = 1
    from frappe.sessions import get_csrf_token

    context.joining_csrf_token = get_csrf_token()
