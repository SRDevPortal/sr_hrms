"""Business-calendar filtering must work before a company is configured too."""
import unittest
from unittest.mock import patch

from sr_hrms.access import policies


class HolidayListVisibilityTests(unittest.TestCase):
    def test_administrator_without_company_has_valid_filter(self):
        with patch.object(policies, '_company_condition', return_value=''):
            condition = policies.holiday_list_query('Administrator')
        self.assertTrue(condition.startswith('1=1 AND '))
        self.assertIn('custom_sr_leave_application', condition)
        self.assertIn('custom_sr_leave_calculation_snapshot', condition)

    def test_company_scope_is_preserved(self):
        scoped = "`tabHoliday List`.`company` = 'UAT Company'"
        with patch.object(policies, '_company_condition', return_value=scoped):
            condition = policies.holiday_list_query('hr@example.invalid')
        self.assertTrue(condition.startswith(scoped + ' AND '))
