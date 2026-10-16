frappe.ui.form.on("Leave Type", {
	setup(frm) {
		// Autocomplete suggestions are optional. ignore_validation is a client
		// control option, not a persisted DocField property in Frappe v15.
		frm.set_df_property("leave_type_name", "ignore_validation", 1);
	},
	onload(frm) {
		if (frm.is_new()) {
			frappe.call({
				method: "sr_hrms.services.leave_type_rules.get_leave_type_form_defaults",
			}).then(({ message }) => {
				if (message?.company && !frm.doc.company) {
					frm.set_value("company", message.company);
				}
				if (message?.leave_type_options) {
						const control = frm.fields_dict.leave_type_name;
						// Native Leave Type keeps its unique Data column. Reuse the
						// existing autocomplete widget solely for optional suggestions.
						if (!control.set_data) {
							control.refresh();
							const prototype = frappe.ui.form.ControlAutocomplete.prototype;
							for (const method of ["get_awesomplete_settings", "setup_awesomplete", "get_data", "set_data", "parse_options"])
								control[method] = prototype[method];
							control.setup_awesomplete();
						}
						control.set_data(message.leave_type_options);
				}
				if (message?.existing_leave_types?.length) {
					frm.set_intro(
						__("Already available for {0}: {1}. Use this page only to create an additional Leave Type.",
							[message.company, message.existing_leave_types.join(", ")]),
						"blue"
					);
				}
			});
		}
	},
	refresh(frm) {
		frm.set_df_property("leave_type_name", "placeholder", __("Select or type a Leave Type"));
		if (frm.is_new()) {
			frm.set_intro(__("Define how this type behaves. Set employee leave days later in Leave Policy."), "blue");
		} else {
			frm.add_custom_button(__("Configure Entitlement"), () => {
				frappe.set_route("List", "Leave Policy", { company: frm.doc.company });
			});
		}
	},
	leave_category(frm) {
		const is_lwp = frm.doc.leave_category === "Leave Without Pay";
		frm.set_value("is_leave_without_pay", is_lwp ? 1 : 0);
		frm.set_value("paid_leave", is_lwp ? 0 : 1);
	},
});

frappe.ui.form.on("Leave Type", {
 refresh(frm) {
  if (["Party", "DH"].includes(frm.doc.leave_type_name)) frm.set_intro(__("Use Attendance Request > Party / DH for a full paid day without earned-leave deduction."), "blue");
  if (frm.doc.leave_type_name === "NH") frm.set_intro(__("Add NH dates in the Holiday HRO Calendar. Work on these dates follows the company holiday-work benefit policy."), "blue");
 }
});
