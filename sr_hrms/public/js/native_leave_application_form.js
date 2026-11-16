frappe.ui.form.handlers["Leave Application"] = {};
async function show_comp_off_balance(frm) {
  if (!frm.doc.employee) return;
  const hr = frappe.session.user === 'Administrator' ||
    ['HR HRO', 'Admin HRO', 'HR Manager HRO'].some(role => frappe.user.has_role(role));
  if (frm.doc.custom_sr_approval_policy && !hr && frm.doc.employee !== frappe.boot?.hro_employee) return;
  const employee = frm.doc.employee;
  const {message: b} = await frappe.call({method: "sr_hrms.services.holiday_benefits.leave_balance", args: {employee}});
  if (frm.doc.employee !== employee || !b) return;
  const escape = frappe.utils.escape_html;
  const expiry = b.next_expiry?.expiry_date ? `${b.next_expiry.balance} day(s) expire after ${frappe.datetime.str_to_user(b.next_expiry.expiry_date)}` : (b.balance > 0 ? "No expiry on remaining credits" : "No unused credits");
  frm.dashboard.set_headline_alert(`<b>Comp-off leave:</b> Available ${escape(String(b.balance))} · Reserved ${escape(String(b.reserved))} · Used ${escape(String(b.used))} · Expired ${escape(String(b.expired))}<br>${escape(expiry)}. Earliest expiry is used first; validity follows the policy for the work date.`);
}

frappe.ui.form.on("Leave Application", {
  onload(frm) {
    if (frm.is_new()) {
      frm.doc.custom_sr_managed = 1;
      if (!frm.doc.status || frm.doc.status === 'Open') frm.doc.status = 'Draft';
    }
    set_leave_employee_defaults(frm);
    update_total_leave_days(frm);
  },

  setup(frm) {
    frm.set_query("leave_type", () => ({
      filters: {
        company: frm.doc.company || "__company_not_selected__",
        disabled: 0,
      },
    }));
  },

  employee(frm) {
    show_comp_off_balance(frm);
    // Company is fetched from Employee HRO. Clear any previous selection so a
    // Leave Type from another employee/company cannot remain on the form.
    frm.set_value("leave_type", null);
    update_total_leave_days(frm);
  },

  leave_type(frm) { show_rotation_balance(frm); },
  use_comp_off(frm) { show_rotation_balance(frm); },

  from_date(frm) {
    set_single_day_half_day_date(frm);
    update_total_leave_days(frm);
  },

  to_date(frm) {
    set_single_day_half_day_date(frm);
    update_total_leave_days(frm);
  },

  half_day(frm) {
    if (!frm.doc.half_day) {
      frm.set_value("half_day_date", null);
    } else {
      set_single_day_half_day_date(frm);
    }
    update_total_leave_days(frm);
  },

  half_day_date(frm) {
    update_total_leave_days(frm);
  },

  async refresh(frm) {
    show_rotation_balance(frm);
    // Managed leave must reverse through the application workflow so reserved
    // comp-off and paid-leave balances are restored together.
    if (frm.doc.custom_sr_managed && frm.doc.docstatus === 1) {
      frm.page.clear_secondary_action();
    }
    show_comp_off_balance(frm);
    set_leave_employee_read_only(frm);
    sr_hrms.update_request_guidance(frm);
    if (frm.is_new() || frm.is_dirty()) return;
    const is_requester = frm.doc.requested_by === frappe.session.user;
    const is_manager = (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"));
    let can_review = is_manager;
    if (frm.doc.custom_sr_approval_policy && frm.doc.status === 'Pending Approval') {
      const {message} = await frappe.call({method:'sr_hrms.services.policy_approvals.can_review_leave',args:{name:frm.doc.name}});
      can_review = Boolean(message);
    }
    if (frm.doc.status === "Draft" && (is_requester || is_manager)) {
      frm.add_custom_button(__("Submit for Approval"), () => sr_hrms.run_request_action(frm, "submit_for_approval"));
      frm.add_custom_button(__("Cancel"), () => sr_hrms.run_request_action(frm, "cancel_application"));
    }
    if (frm.doc.status === "Pending Approval") {
      if (can_review) {
        frm.add_custom_button(__("Approve"), () => sr_hrms.run_request_action(frm, "approve"), __("Review"));
        frm.add_custom_button(__("Reject"), () => {
          frappe.prompt(
            [{ fieldname: "review_notes", fieldtype: "Small Text", label: __("Review Notes"), reqd: 1 }],
            (values) => sr_hrms.run_request_action(frm, "reject", values),
            __("Reject Leave Application"),
          );
        }, __("Review"));
      }
      if (is_requester || is_manager) {
        frm.add_custom_button(__("Cancel"), () => sr_hrms.run_request_action(frm, "cancel_application"));
      }
    }
    if (frm.doc.status === "Approved" && is_manager) {
      frm.add_custom_button(__("Cancel Leave"), () => {
        frappe.prompt(
          [{ fieldname: "reason", fieldtype: "Small Text", label: __("Cancellation Reason"), reqd: 1 }],
          (values) => sr_hrms.run_request_action(frm, "cancel_application", values),
          __("Cancel Leave Application"),
        );
      });
    }
  },
});

function set_leave_employee_defaults(frm) {
  if (!frm.is_new() || frm.doc.employee) return;
  frappe.call({ method: "sr_hrms.services.attendance.rules.get_employee_request_defaults" })
    .then(({ message }) => {
      if (message?.employee && !frm.doc.employee) frm.set_value(message);
    });
}

function set_leave_employee_read_only(frm) {
  const self_service = frappe.user.has_role("Employee HRO")
    && !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
    && !frappe.user.has_role("HR User HRO");
  frm.set_df_property("employee", "read_only", self_service ? 1 : 0);
}

function set_single_day_half_day_date(frm) {
  if (
    frm.doc.half_day
    && frm.doc.from_date
    && frm.doc.from_date === frm.doc.to_date
    && frm.doc.half_day_date !== frm.doc.from_date
  ) {
    frm.set_value("half_day_date", frm.doc.from_date);
  }
}

async function update_total_leave_days(frm) {
  show_rotation_balance(frm);
  if (frm.doc.status && frm.doc.status !== "Draft") return;
  const { employee, from_date, to_date, half_day, half_day_date } = frm.doc;
  const request_id = (frm._leave_preview_id || 0) + 1;
  frm._leave_preview_id = request_id;
  if (!employee || !from_date || !to_date || (half_day && !half_day_date)) return;
  try {
    const result = await frappe.call({method: "sr_hrms.services.leave.preview_leave_days",
      args: {employee, from_date, to_date, half_day, half_day_date}});
    if (request_id !== frm._leave_preview_id || (frm.doc.status && frm.doc.status !== "Draft")) return;
    const total = result.message.total_leave_days;
    if (Number(frm.doc.total_leave_days || 0) !== total) await frm.set_value("total_leave_days", total);
  } catch (error) {
    if (request_id === frm._leave_preview_id) await frm.set_value("total_leave_days", 0);
  }
}

frappe.ui.form.on("Leave Application", {onload(frm) { if(frm.is_new()) frm.doc.custom_sr_managed=1; }});

async function show_rotation_balance(frm) {
  const control = frm.fields_dict.rotation_balance;
  if (!control) return;
  const hr = frappe.session.user === 'Administrator' || ['HR HRO','Admin HRO','HR Manager HRO'].some(role=>frappe.user.has_role(role));
  if (frm.doc.custom_sr_approval_policy && !hr && frm.doc.employee !== frappe.boot?.hro_employee) {
    frm.toggle_display('rotation_balance',false); return;
  }
  const id = frm._rotation_preview_id = (frm._rotation_preview_id || 0) + 1;
  if (!frm.doc.employee || !frm.doc.from_date || frm.doc.use_comp_off) {
    frm.toggle_display('rotation_balance', false); return;
  }
  const draft = !frm.doc.status || frm.doc.status === 'Draft';
  try {
    const {message:b} = await frappe.call({method:'sr_hrms.services.rotational_off.preview',args:{
      employee:frm.doc.employee, from_date:frm.doc.from_date,
      to_date:frm.doc.to_date, leave_type:draft ? frm.doc.leave_type : null,
      half_day:frm.doc.half_day, half_day_date:frm.doc.half_day_date,
      name:frm.is_new() ? null : frm.doc.name
    }});
    if (id !== frm._rotation_preview_id) return;
    frm.toggle_display('rotation_balance', Boolean(b?.enabled));
    if (!b?.enabled) return;
    const esc = v=>frappe.utils.escape_html(String(v ?? 0));
    const allocation = draft ? b : {weekly_off:frm.doc.weekly_off_days,paid:frm.doc.paid_leave_days,unpaid:frm.doc.unpaid_leave_days};
    control.$wrapper.html(`<div class="alert alert-info"><b>Rotational weekly-off balance</b><br>
      Monthly quota: ${esc(b.quota)} | Scheduled: ${esc(b.scheduled)} | Used: ${esc(b.used)} | Reserved: ${esc(b.reserved)} | Available: ${esc(b.available)}
      <br>This request: ${esc(allocation.weekly_off)} weekly off + ${esc(allocation.paid)} paid leave + ${esc(allocation.unpaid)} unpaid.
      <br>Submission reserves balance; approval applies it. Rejection/cancellation releases it. Unused off expires monthly without extra pay.</div>`);
  } catch (error) {
    if (id === frm._rotation_preview_id) {
      frm.toggle_display('rotation_balance', true);
      control.$wrapper.text('Unable to preview weekly-off/leave split. Check the dates and leave type before submitting.');
    }
  }
}
