import frappe
from frappe import _
from frappe.utils import getdate

from sr_hrms.sr_hrms.doctype.company_master import CompanyMaster
from sr_hrms.services.attendance.rules import clean_label, validate_date_range


class HolidayListHRO(CompanyMaster):
    master_label_field = "holiday_list_name"

    def before_validate(self):
        self.holiday_list_name = clean_label(self.holiday_list_name)

    def validate(self):
        super().validate()
        validate_date_range(self.from_date, self.to_date)
        seen = set()
        for row in self.holidays:
            holiday_date = getdate(row.holiday_date)
            if holiday_date < getdate(self.from_date) or holiday_date > getdate(self.to_date):
                frappe.throw(_("Holiday HRO row {0} is outside the Holiday List HRO period.").format(row.idx))
            if holiday_date in seen:
                frappe.throw(_("Holiday HRO date {0} is duplicated.").format(holiday_date))
            seen.add(holiday_date)
        self.set("holidays", sorted(self.holidays, key=lambda row: getdate(row.holiday_date)))
