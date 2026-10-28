frappe.ui.form.handlers["Salary Slip"] = {};
frappe.ui.form.on('Salary Slip', {refresh(frm) { sr_hrms.setup_salary_detail_grid(frm); }});
frappe.ui.form.on("Salary Slip", {
	validate(frm) {
		if (frm.is_new() && !frm.doc.payroll_entry) {
			frappe.throw(__("Generate Salary Slips from a Payroll Entry."));
		}
	},
	refresh(frm) {
		if (!frm.is_new() && !frm.is_dirty() && frm.doc.status === "Submitted") {
			frm.add_custom_button(__("Download Payslip PDF"), () => download_hrms_payslip(frm));
		}
		const can_manage_payroll = (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
			|| frappe.user.has_role("Accounts Manager HRO");
		if (!can_manage_payroll) {
			return;
		}
		if (!frm.is_new() && frm.doc.status === "Draft") {
			frm.add_custom_button(__("Submit Salary Slip"), () => {
				return sr_hrms.run_request_action(frm, "submit_slip");
			});
		}
		if (!frm.is_new() && frm.doc.status === "Submitted") {
			frm.add_custom_button(__("Cancel Salary Slip"), () => {
				return sr_hrms.run_request_action(frm, "cancel_slip");
			});
		}
	},
});

async function download_hrms_payslip(frm) {
	if (frm.__pdf_download_pending) return;
	frm.__pdf_download_pending = true;
	try {
		const params = new URLSearchParams({ doctype: "Salary Slip", name: frm.doc.name,
			format: "HRMS Payslip HRO", no_letterhead: "1" });
		const response = await fetch(`/api/method/frappe.utils.print_format.download_pdf?${params}`, {
			credentials: "same-origin",
		});
		if (!response.ok || !response.headers.get("content-type")?.includes("application/pdf")) {
			throw new Error(__("PDF download failed. Check print permission and the server PDF renderer."));
		}
		const url = URL.createObjectURL(await response.blob());
		const link = document.createElement("a");
		link.href = url;
		link.download = `Payslip-${frm.doc.name.replace(/[^a-zA-Z0-9_-]/g, "_")}.pdf`;
		document.body.appendChild(link);
		link.click();
		link.remove();
		setTimeout(() => URL.revokeObjectURL(url), 60000);
	} catch (error) {
		frappe.msgprint(error.message);
	} finally {
		frm.__pdf_download_pending = false;
	}
}

frappe.ui.form.on("Salary Slip", {onload(frm) { if(frm.is_new()) frm.doc.custom_sr_managed=1; }});
