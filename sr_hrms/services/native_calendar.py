"""Native holiday and leave-period controllers with the existing app rules."""
import frappe
from erpnext.setup.doctype.holiday_list.holiday_list import HolidayList
from hrms.hr.doctype.leave_period.leave_period import LeavePeriod
from sr_hrms.services.native_master_controllers import ScopedLabel
from sr_hrms.services.native_leave_period_rules import LeavePeriodRules


class NativeHolidayList(ScopedLabel, HolidayList):
    pass  # Native date, duplicate, sorting and total validation remains active.


class NativeLeavePeriod(LeavePeriodRules, LeavePeriod):
    def before_validate(self):
        if self.get('period_name'):
            LeavePeriodRules.before_validate(self)
            self.is_active = int(self.status == 'Open')

    def validate(self):
        LeavePeriod.validate(self)
        if self.get('period_name'):
            LeavePeriodRules.validate(self)
