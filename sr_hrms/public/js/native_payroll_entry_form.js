frappe.ui.form.handlers["Payroll Entry"] = {};
frappe.ui.form.on("Payroll Entry", {
	setup(frm) {
		frm.set_query("attendance_period", () => ({filters: {company: frm.doc.company, status: "Closed"}}));
		frm.set_query("payroll_period", () => ({filters: {company: frm.doc.company, status: "Open"}}));
	},
	async payroll_period(frm) {
		if (!frm.doc.payroll_period || !["Draft", "Calculated"].includes(frm.doc.status || "Draft")) return;
		const selected = frm.doc.payroll_period;
		const {message: period} = await frappe.db.get_value("Payroll Cycle", selected, ["from_date", "to_date"]);
		if (frm.doc.payroll_period !== selected || !period) return;
		const start = moment(period.from_date);
		if (start.date() === 1 && start.clone().endOf("month").format("YYYY-MM-DD") === period.to_date) {
			const old_end = frm.doc.end_date;
			const values = {start_date: period.from_date, end_date: period.to_date};
			if (!frm.doc.payment_date || frm.doc.payment_date === old_end) values.payment_date = period.to_date;
			await frm.set_value(values);
		} else {
			frappe.show_alert(__("This period covers more than one month or a partial month. Choose the payroll month's start and end dates."));
		}
	},
	async onload(frm) {
		await set_payroll_defaults(frm);
		if (frm.is_new() && !frm.doc.posting_date) frm.set_value("posting_date", frappe.datetime.get_today());
		frm.set_df_property("payroll_period", "description", __("Optional. Select a monthly period to fill payroll dates automatically."));
		frm.set_df_property("posting_date", "description", __("Defaults to today. Change only when recording payroll on another date."));
		frm.set_df_property("payment_date", "description", __("Planned payment date; defaults to the payroll end date. This does not mark payroll as paid."));
	},
	company: set_payroll_defaults,
	currency: set_payroll_defaults,
	validate: set_payroll_defaults,
	payroll_type(frm) {
		frm.trigger("refresh");
	},
	refresh(frm) {
		// Keep historical unsupported records readable, but do not offer new
		// payroll runs which the calculation service cannot process.
		frm.set_df_property('payroll_type', 'options', frm.doc.payroll_type && frm.doc.payroll_type !== 'Regular'
			? ['Regular', frm.doc.payroll_type].join('\n') : 'Regular');
		frm.set_df_property('payroll_type', 'description', __('Regular monthly payroll only. Use Final settlement for employee exits.'));
		frm.set_intro(__("Calculate regular monthly salaries here. Use Employee Separation for exit clearance and final settlement based on the submitted final-month salary slip."), "blue");
		if (frm.doc.end_date && frm.doc.end_date >= frappe.datetime.get_today()) {
			frm.set_intro(__("This month has not ended. Only a configured demo site can preview salary slips; submission and payment remain blocked until month end."), "orange");
		}
		if (frm.doc.payroll_type && frm.doc.payroll_type !== "Regular") {
			frm.clear_custom_buttons();
			if (frm.doc.payroll_type === "Full and Final") {
				frm.set_intro(__("Use Employee Separation to combine the final-month salary slip with reviewed additions, deductions and exit clearance."), "blue");
				frm.add_custom_button(__("Open Final Settlements"), () => frappe.set_route("List", "Employee Separation"));
				return;
			}
			frm.set_intro(__("This payroll type is not supported. Calculation and salary-slip generation are disabled."), "orange");
			return;
		}
		const can_manage_payroll = (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
			|| frappe.user.has_role("Accounts Manager HRO");
		if (frm.is_new() || !can_manage_payroll) {
			return;
		}
		const can_download_salary = ["HR HRO", "Admin HRO", "HR Manager HRO"].some(role => frappe.user.has_role(role))
			|| frappe.session.user === "Administrator";
		if (can_download_salary && ["Generated", "Reviewed", "Approved", "Submitted", "Paid/Locked"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Download Salary Excel"), () => {
				const method = "sr_hrms.services.salary_export.download_salary_excel";
				window.open(`/api/method/${method}?payroll_entry=${encodeURIComponent(frm.doc.name)}`, "_blank");
			});
		}
		if (["Draft", "Calculated"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Calculate Salary Days"), () => {
				return sr_hrms.run_request_action(frm, "calculate_salary_days");
			});
		}
		if (["Draft", "Calculated", "Generated"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Generate Salary Slips"), () => {
				return sr_hrms.run_request_action(frm, "generate_salary_slips");
			});
		}
		if (frm.doc.status === "Generated") {
			frappe.db.get_value("Company Payroll Settings", frm.doc.company, "maker_checker_required")
				.then((response) => {
					if (response.message && response.message.maker_checker_required) {
						frm.add_custom_button(__("Mark Reviewed"), () => {
							frappe.prompt({fieldname: "remarks", fieldtype: "Small Text", label: __("Review Remarks")},
								(values) => sr_hrms.run_request_action(frm, "mark_reviewed", values),
								__("Review Payroll"));
						});
					} else {
						frm.add_custom_button(__("Submit Payroll"), () => {
							return sr_hrms.run_request_action(frm, "submit_payroll");
						});
					}
			});
		}
		if (frm.doc.status === "Reviewed") {
			frm.add_custom_button(__("Approve Payroll"), () => {
				return sr_hrms.run_request_action(frm, "approve_payroll");
			});
		}
		if (frm.doc.status === "Approved") {
			frm.add_custom_button(__("Submit Payroll"), () => {
				return sr_hrms.run_request_action(frm, "submit_payroll");
			});
		}
		if (frm.doc.status === "Submitted") {
			frm.add_custom_button(__("Mark Paid and Lock"), () => {
				return sr_hrms.run_request_action(frm, "mark_paid_and_lock");
			});
			frm.add_custom_button(__("Reverse Payroll"), () => {
				frappe.prompt({fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1},
					(values) => sr_hrms.run_request_action(frm, "reverse_payroll", values),
					__("Reverse Payroll"));
			});
		}
		if (["Generated", "Reviewed"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Withdraw for Recalculation"), () => {
				frappe.prompt({fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1},
					(values) => sr_hrms.run_request_action(frm, "withdraw_for_recalculation", values),
					__("Withdraw Payroll"));
			});
		}
		if (["Reversed", "Cancelled"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Create Replacement"), () => {
				frappe.call({
					method: "sr_hrms.api.payroll.create_replacement",
					args: {payroll_entry: frm.doc.name},
					freeze: true,
				}).then((response) => {
					frappe.set_route("Form", "Payroll Entry", response.message);
				});
			});
		}
	},
});

async function set_payroll_defaults(frm) {
	const values = {};
	if (!frm.doc.payroll_frequency) values.payroll_frequency = "Monthly";
	if (frm.doc.company) {
		const company = frm.doc.company;
		const {message} = await frappe.db.get_value("Company", company, "default_currency");
		if (frm.doc.company !== company) return;
		const currency = message?.default_currency;
		if (currency) {
			if (!frm.doc.currency) values.currency = currency;
			if ((frm.doc.currency || currency) === currency && Number(frm.doc.exchange_rate) !== 1) {
				values.exchange_rate = 1;
			}
		}
	}
	if (Object.keys(values).length) await frm.set_value(values);
}

frappe.ui.form.on("Payroll Entry", {onload(frm) { if(frm.is_new()) frm.doc.custom_sr_managed=1; }});

// Guided orchestration uses existing attendance-close and payroll actions.
function open_payroll_guide(frm) {
    const esc = v => frappe.utils.escape_html(String(v ?? ''));
    let options = [], revision = 0, loadRevision = 0, state = null, timer = null, busy = false;
    const dialog = new frappe.ui.Dialog({title: __('Run monthly payroll'), size: 'extra-large', fields: [
        {fieldtype:'HTML', fieldname:'steps'},
        {fieldtype:'Link', fieldname:'company', label:'Company', options:'Company', reqd:1, default:frm.doc.company},
        {fieldtype:'HTML', fieldname:'month_ui'},
        {fieldtype:'MultiSelectPills', fieldname:'employees', label:'Employees', reqd:1, get_data:txt=>options.filter(p=>(p.label+' '+p.value).toLowerCase().includes((txt||'').toLowerCase()))},
        {fieldtype:'Button', fieldname:'select_all', label:'Select all eligible employees'},
        {fieldtype:'HTML', fieldname:'review'}
    ]});
    const wrapper = dialog.fields_dict.review.$wrapper;
    const call = async (method,args) => (await frappe.call({method:'sr_hrms.services.payroll_wizard.'+method,args})).message;
    const month = () => dialog.fields_dict.month_ui.$wrapper.find('input').val();
    const args = () => ({company:dialog.get_value('company'),month:month()+'-01',employees:JSON.stringify(dialog.get_value('employees')||[]),payroll_entry:!frm.is_new()&&frm.doc.status==='Draft'?frm.doc.name:null});
    const steps = active => dialog.fields_dict.steps.$wrapper.html(`<div style="display:flex;gap:12px;flex-wrap:wrap;margin:4px 0 20px">${['Choose employees','Review attendance','Review salary','Generate slips'].map((x,i)=>`<span style="padding:8px 12px;border-radius:8px;background:${i===active?'#e7efff':'#f3f4f6'};font-weight:${i===active?600:400}">${i+1}. ${x}</span>`).join('')}</div>`);
    const action = (label,fn,disabled=false) => {dialog.set_primary_action(label,async()=>{if(busy)return;busy=true;dialog.get_primary_btn().prop('disabled',true);try{await fn();}finally{busy=false;if(!dialog.get_primary_btn().data('blocked'))dialog.get_primary_btn().prop('disabled',false);}});dialog.get_primary_btn().data('blocked',disabled).prop('disabled',disabled);};
    const errors = items => items.length?`<div class="alert alert-warning"><strong>Resolve before continuing</strong><ul>${items.map(x=>`<li>${esc(x)}</li>`).join('')}</ul><a href="/app/salary-structure-assignment" target="_blank">Salary setup</a> · <a href="/app/employee-payroll-profile" target="_blank">Payroll profiles</a> · <a href="/app/attendance-period" target="_blank">Attendance periods</a></div>`:'';
    async function changed() {
        const key=++loadRevision;revision++;clearTimeout(timer);state=null;steps(0);wrapper.html('<p>Select employees, then review attendance. No payroll is saved at this step.</p>');
        action('Review attendance',review);
        options=[];await dialog.set_value('employees',[]);
        if(dialog.get_value('company')&&month()) {const rows=await call('eligible_employees',{company:dialog.get_value('company'),month:month()+'-01'});if(key===loadRevision)options=rows;}
    }
    async function review(background=false) {
        if(!dialog.get_value('company')||!month()||!(dialog.get_value('employees')||[]).length){frappe.msgprint('Choose company, month and employees.');return;}
        const key=++revision;wrapper.html('<p>Checking attendance and salary setup…</p>');
        const result=await call('review',args());if(key!==revision)return;if(background===true&&state&&JSON.stringify(state)===JSON.stringify(result)){timer=setTimeout(()=>{if(dialog.$wrapper.is(':visible'))review(true);},5000);return;}state=result;steps(1);
        wrapper.html(`${errors(result.issues)}${result.suggested_employees?.length?`<div class="alert alert-info"><p><strong>Continue with ${result.suggested_employees.length} remaining employee(s)</strong></p><p>${result.employees.filter(r=>result.suggested_employees.includes(r.employee)).map(r=>esc(r.employee_name)).join(", ")}</p><button class="btn btn-primary sr-guide-remaining">Use these ${result.suggested_employees.length} employees</button><p class="small">Other employees and their saved attendance will remain unchanged. You can run their payroll separately.</p></div>`:""}<h4>${esc(result.start)} to ${esc(result.end)}</h4>${Object.keys(result.attendance_coverage||{}).length?`<p class="text-success">Attendance already verified for ${Object.keys(result.attendance_coverage).length} selected employee(s). Saved batches will be used together in this payroll.</p>`:""}<p>Attendance: <strong>${esc(result.processing?.state || result.status)}</strong>${result.status==='Processing'?` · ${result.processed_days}/${result.total_days} days processed`:''}</p>${result.status==='Processing'?`<p class="text-muted">${esc(result.processing?.message || 'Checking background progress?')}</p>`:''}${result.processing_error?`<div class="alert alert-danger">${esc(result.processing_error)}</div>`:''}<div style="overflow:auto;max-height:360px"><table class="table table-bordered"><thead><tr><th>Employee</th><th>Attendance summary</th><th>Dates without records</th><th>Review / fix</th></tr></thead><tbody>${result.employees.map(r=>`<tr><td>${esc(r.employee_name)}<br><small>${esc(r.employee)}</small></td><td>${Object.entries(r.counts).map(([k,v])=>`${esc(k)}: ${v}`).join('<br>')||'No records'}<details><summary>Daily details</summary>${(r.days||[]).map(d=>`<a href="/app/attendance/${encodeURIComponent(d.name)}" target="_blank">${esc(d.date)}</a>: ${esc(d.status)} (${esc(d.processing)})`).join('<br>')}</details></td><td>${r.missing_dates.length?`<details><summary>${r.missing_dates.length} dates</summary>${r.missing_dates.map(esc).join(', ')}</details>`:'None'}</td><td><a href="/app/attendance?employee=${encodeURIComponent(r.employee)}" target="_blank">Open attendance</a></td></tr>`).join('')}</tbody></table></div><p class="text-muted">Closing rechecks punches, leave and policy rules. Dates without records are processed using those rules; they are not automatically marked Present. Review the final figures after processing.</p><button class="btn btn-default sr-guide-refresh">Refresh review</button>${result.existing_payroll.map(p=>` <a class="btn btn-default" href="/app/payroll-entry/${encodeURIComponent(p.name)}">Open existing payroll</a>`).join('')}`);
        wrapper.find('.sr-guide-refresh').on('click',()=>review());
        wrapper.find('.sr-guide-remaining').on('click',async()=>{const names=[...result.suggested_employees];await dialog.set_value('employees',names);await review();});
        if(result.status==='Processing'){
            action('Processing attendance…',()=>{},true);timer=setTimeout(()=>{if(dialog.$wrapper.is(':visible'))review();},3000);return;
        }
        if(result.status==='Closed') action('Calculate & review salary',async()=>{const data=await call('calculate',{...args(),token:state.token});await salary(data);},!!result.issues.length);
        else action('Confirm & finalise attendance',()=>new Promise(resolve=>frappe.confirm('Finalise attendance for the displayed employees and dates? This will lock attendance after policy checks. You will review final attendance before calculating salary.',async()=>{try{await call('confirm_attendance',{...args(),token:state.token});await review();}finally{resolve();}},resolve)),!!result.issues.length);
    }
    async function salary(data) {
        clearTimeout(timer);steps(2);
        for(const key of ['company','employees','select_all'])dialog.set_df_property(key,'read_only',1);
        dialog.fields_dict.month_ui.$wrapper.find('input').prop('disabled',true);
        wrapper.html(`${errors(data.issues)}<h4>Salary preview</h4><p>Payroll ${esc(data.payroll_entry)} · ${esc(data.currency)}. No slips submitted and no payment recorded.</p><div style="overflow:auto;max-height:430px"><table class="table table-bordered"><thead><tr><th>Employee</th><th>Payable days</th><th>Earnings</th><th>Deductions</th><th>Net salary</th></tr></thead><tbody>${data.rows.map(r=>`<tr><td>${esc(r.employee_name)}<details><summary>View breakdown</summary>${r.components.map(c=>`${esc(c.component)} (${esc(c.type)}): ${esc(c.amount)}`).join('<br>')}</details></td><td>${esc(r.payable_days)}</td><td>${esc(r.gross)}</td><td>${esc(r.deductions)}</td><td><strong>${esc(r.net)}</strong></td></tr>`).join('')}</tbody></table></div><button class="btn btn-default sr-guide-salary-refresh">Refresh salary preview</button> <a href="/app/payroll-entry/${encodeURIComponent(data.payroll_entry)}">Open saved payroll</a>`);
        wrapper.find('.sr-guide-salary-refresh').on('click',async()=>salary(await call('salary_review',{payroll_entry:data.payroll_entry})));
        action('Generate salary slips',()=>new Promise(resolve=>frappe.confirm('Generate draft salary slips for this payroll? Payment and accounting posting remain separate.',async()=>{try{await call('generate',{payroll_entry:data.payroll_entry,token:data.token});steps(3);wrapper.html(`<div class="alert alert-success"><strong>Salary slips generated</strong><p>Review and follow your existing approval process. No payment or accounting posting was performed.</p><a href="/app/payroll-entry/${encodeURIComponent(data.payroll_entry)}">Open payroll and salary slips</a></div>`);action('Open payroll',()=>{dialog.hide();frappe.set_route('Form','Payroll Entry',data.payroll_entry);});}finally{resolve();}},resolve)),!!data.issues.length);
    }
    dialog.fields_dict.company.df.onchange=changed;
    dialog.fields_dict.employees.df.onchange=()=>{revision++;state=null;clearTimeout(timer);steps(0);wrapper.html('<p class="text-muted">Selected: '+(dialog.get_value('employees')||[]).map(id=>esc(options.find(p=>p.value===id)?.label||id)).join(', ')+'</p>');action('Review attendance',review);};
    dialog.fields_dict.select_all.input.onclick=()=>dialog.set_value('employees',options.map(p=>p.value));
    dialog.fields_dict.month_ui.$wrapper.html(`<label class="control-label">Payroll month <span class="text-danger">*</span></label><input class="form-control sr-guide-month" type="month" value="${esc((frm.doc.start_date||frappe.datetime.get_today()).slice(0,7))}"><br>`).find('input').on('change',changed);
    dialog.$wrapper.on('hidden.bs.modal',()=>{revision++;clearTimeout(timer);});
    dialog.show();
    if(!frm.is_new()&&['Calculated','Generated'].includes(frm.doc.status))call('salary_review',{payroll_entry:frm.doc.name}).then(salary);
    else changed();
}
frappe.ui.form.on('Payroll Entry', {
    refresh(frm) {
        const allowed=frappe.session.user==='Administrator'||['HR HRO','HR Manager HRO','Admin HRO','Accounts Manager HRO'].some(r=>frappe.user.has_role(r));
        if (allowed) frm.add_custom_button(__('Payroll readiness'), () => frappe.set_route('payroll-readiness'));
        if(allowed && (frm.is_new()||['Draft','Calculated','Generated'].includes(frm.doc.status))) {
            frm.add_custom_button(__('Run payroll guide'),()=>open_payroll_guide(frm));
            if(frm.is_new()&&!frm.__guide_opened){frm.__guide_opened=true;setTimeout(()=>open_payroll_guide(frm),300);}
        }
    }
});
