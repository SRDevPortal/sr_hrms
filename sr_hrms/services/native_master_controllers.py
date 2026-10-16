"""Keep migrated master IDs stable while their display labels remain editable."""
from erpnext.setup.doctype.designation.designation import Designation
from hrms.hr.doctype.employment_type.employment_type import EmploymentType


class ScopedLabel:
    def _sync_autoname_field(self):
        if self.get("company"):
            return
        super()._sync_autoname_field()


class NativeDesignation(ScopedLabel, Designation):
    pass


class NativeEmploymentType(ScopedLabel, EmploymentType):
    pass


from erpnext.setup.doctype.branch.branch import Branch


class NativeBranch(ScopedLabel, Branch):
    pass
