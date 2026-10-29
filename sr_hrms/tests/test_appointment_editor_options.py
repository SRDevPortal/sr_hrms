import unittest
from unittest.mock import patch

import frappe
from sr_hrms.services import appointments


class AppointmentEditorOptionsTests(unittest.TestCase):
    def test_company_scoped_readable_dropdowns(self):
        rows = {
            'Designation': [frappe._dict(name='hash-1', designation_name='Engineer')],
            'Department': [frappe._dict(name='Operations - B', department_name='Operations')],
            'Employment Type': [frappe._dict(name='hash-2', employee_type_name='Full Time')],
            'Branch': [],
        }
        with patch.object(appointments, 'require_hr'), \
                patch.object(appointments, 'company', return_value='Buopso'), \
                patch.object(frappe, 'get_list', side_effect=lambda dt, **kw: rows[dt]) as query:
            result = appointments.editor_options()
        self.assertEqual(result, dict(designation=['Engineer'], department=['Operations'],
            employment_type=['Full Time'], work_location=[]))
        for call in query.call_args_list:
            self.assertEqual(call.kwargs['filters']['company'], 'Buopso')
            self.assertNotIn('ignore_permissions', call.kwargs)
            if call.args[0] == 'Department':
                self.assertEqual(call.kwargs['filters']['is_group'], 0)

    def test_access_denied_before_loading_masters(self):
        with patch.object(appointments, 'require_hr', side_effect=frappe.PermissionError), \
                patch.object(frappe, 'get_list') as query:
            with self.assertRaises(frappe.PermissionError):
                appointments.editor_options()
            query.assert_not_called()
