"""The existing entitlement editor backed by native Leave Policy and its rows."""
from hrms.hr.doctype.leave_policy.leave_policy import LeavePolicy
from sr_hrms.services.leave_policy_rules import LeavePolicyRules


class NativeLeavePolicy(LeavePolicyRules, LeavePolicy):
    def before_validate(self):
        self.policy_name = self.policy_name or self.title
        LeavePolicyRules.before_validate(self)
        self.title = self.policy_name

    def validate(self):
        LeavePolicyRules.validate(self)
        LeavePolicy.validate(self)

    def _get_missing_mandatory_fields(self):
        missing = super()._get_missing_mandatory_fields()
        if self.docstatus == 0:
            # The custom editor permits saving an empty policy while setting it
            # up. It remains a native draft until entitlement rows are supplied.
            return [item for item in missing if item[0] != 'leave_policy_details']
        return missing

    def on_update(self):
        if self.docstatus == 0 and self.leave_policy_details:
            self.flags.ignore_permissions = True
            self.flags.native_initial_activation = True
            try:
                self.submit()
            finally:
                self.flags.native_initial_activation = False

    def before_update_after_submit(self):
        self.before_validate()
        self.validate()
