"""Keep the one-save shift assignment flow on native submitted assignments."""
import frappe
from hrms.hr.doctype.shift_assignment.shift_assignment import ShiftAssignment
from sr_hrms.services.shift_assignment_rules import ShiftAssignmentRules


class NativeShiftAssignment(ShiftAssignmentRules, ShiftAssignment):
    def before_validate(self):
        old = self.get_doc_before_save()
        if self.is_new() and not self.start_date and self.from_date:
            self.custom_sr_managed = 1
        if self.custom_sr_managed:
            ShiftAssignmentRules.before_validate(self)
            self.start_date, self.end_date = self.from_date, self.to_date
        else:
            self.from_date, self.to_date = self.start_date, self.end_date

    def validate(self):
        if self.custom_sr_managed:
            ShiftAssignmentRules.validate(self)
        ShiftAssignment.validate(self)

    def after_insert(self):
        if self.custom_sr_managed and self.docstatus == 0:
            # Creating an assignment already activates it in the existing UI.
            # Submit normally so native shift resolution sees the same record.
            self.flags.ignore_permissions = True
            self.submit()

    def before_update_after_submit(self):
        self.before_validate()
        self.validate()

    def on_update_after_submit(self):
        ShiftAssignment.on_update_after_submit(self)
