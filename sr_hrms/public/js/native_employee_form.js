const has_hr_profile_layout = frm => (frm.meta?.fields || []).some(field => field.fieldname === 'custom_sr_ui_profile_tab');
const company_fields = {
  department: "Department",
  designation: "Designation",
  branch: "Branch",
  custom_sr_employee_grade: "Employee Grade",
  employment_type: "Employment Type",
};

frappe.ui.form.on("Employee", {
  onload(frm) {
    if (frm.is_new() && has_hr_profile_layout(frm) && !frm.doc.custom_sr_status) {
      return frm.set_value('custom_sr_status', 'Pending Onboarding');
    }
  },
  setup(frm) {
    Object.keys(company_fields).forEach((fieldname) => {
      frm.set_query(fieldname, () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
    });
    frm.set_query("custom_sr_manager", () => ({filters: {company: frm.doc.company, custom_sr_status: ["in", ["Active", "On Leave"]], name: ["!=", frm.doc.name || ""]}}));
    frm.set_query("reports_to", () => ({
      filters: { company: frm.doc.company, custom_sr_status: ["!=", "Exited"], name: ["!=", frm.doc.name || ""] },
    }));
  },

  refresh(frm) {
    if (frm.doc.custom_sr_status === 'Pending Onboarding' && !has_hr_profile_layout(frm)) {
      frm.dashboard.set_headline_alert(__('Complete and save personal and employment details, then choose Actions > Activate & Send Login Invite.'));
    }
    if (frappe.boot.hro_company) {
      frm.set_df_property('user_id', 'hidden', 1);
      frm.set_df_property('custom_sr_original_joining_date', 'hidden', 1);
      frm.set_df_property('custom_sr_original_joining_date', 'reqd', 0);
      frm.set_df_property('date_of_joining', 'label', __('Joining Date'));
      frm.set_df_property('custom_sr_login_email', 'reqd', frm.is_new() ? 1 : 0);
      frm.set_df_property('custom_sr_login_email', 'read_only', frm.doc.user_id ? 1 : 0);
      frm.set_df_property('custom_sr_login_email', 'description', frm.doc.user_id
        ? __('This employee login is linked automatically. Contact Admin HRO for login access changes.')
        : __('Enter the employee login email. Save to create and link their Employee account automatically.'));
    } else {
      frm.set_df_property('custom_sr_login_email', 'hidden', 1);
    }
    if (frm.is_new()) return;
    if (!frappe.boot.hro_company && (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))) {
      frm.add_custom_button(__("Company Transfer"), () => {
        frappe.new_doc("Employee Transfer", {
          employee: frm.doc.name, employee_name: frm.doc.employee_name,
          source_company: frm.doc.company, source_employee_code: frm.doc.employee_number,
        });
      }, __("Actions"));
    }
    if (frm.doc.user_id === frappe.session.user) {
      frm.add_custom_button(__("Request Profile Change"), () => {
        frappe.new_doc("Employee Profile Change Request", { employee: frm.doc.name });
      }, __("Actions"));
    }
  },

  after_save(frm) {
    const login = frm.doc.__onload?.created_employee_login;
    if (!login) return;
    delete frm.doc.__onload.created_employee_login;
    frappe.msgprint({title: __('Employee login created'), message: __('The employee can use Forgot Password on the login page to set their own password. No default password has been assigned.')});
  },

  date_of_joining(frm) {
    if (frappe.boot.hro_company) {
      return frm.set_value('custom_sr_original_joining_date', frm.doc.date_of_joining);
    }
  },

  company(frm) {
    if (frm.is_new()) {
      Object.keys(company_fields).forEach((fieldname) => frm.set_value(fieldname, null));
      frm.set_value("reports_to", null);
    }
  },

  employee_number(frm) {
    if (frm.doc.employee_number) {
      frm.set_value("employee_number", frm.doc.employee_number.trim().toUpperCase());
    }
  },
});

// The existing employee form, backed by the standard Employee controller.
frappe.ui.form.on("Employee", {
  setup(frm) {
    if (!has_hr_profile_layout(frm)) return;
    frm.set_query("department", () => ({filters: {company: frm.doc.company, disabled: 0}}));
    frm.set_query("branch", () => ({filters: {company: frm.doc.company}}));
    for (const key of ["reports_to", "custom_sr_manager"]) {
      frm.set_query(key, () => ({filters: {company: frm.doc.company, custom_sr_status: ["in", ["Active", "On Leave"]], name: ["!=", frm.doc.name || ""]}}));
    }
  },
  async refresh(frm) {
    if (!has_hr_profile_layout(frm)) return;
    if (frm.is_new() && !frm.doc.custom_sr_status) {
      await frm.set_value("custom_sr_status", "Pending Onboarding");
    }
    frm.set_df_property("user_id", "hidden", 1);
    for (const key of ["naming_series", "gender"]) frm.set_df_property(key, "hidden", 1);
    frm.set_df_property("custom_sr_original_joining_date", "hidden", 1);
    frm.set_df_property("date_of_joining", "label", __("Joining Date"));
    frm.set_df_property("employee_number", "read_only", !frm.is_new());
    frm.set_df_property("custom_sr_login_email", "read_only", !!frm.doc.user_id);
    frm.set_df_property("custom_sr_login_email", "reqd", frm.is_new());
    frm.trigger("custom_sr_status");
  },
  custom_sr_status(frm) {
    if (!has_hr_profile_layout(frm)) return;
    const pending = frm.doc.custom_sr_status === "Pending Onboarding";
    for (const field of ["date_of_birth", "date_of_joining", "gender"]) {
      frm.set_df_property(field, "reqd", !pending);
    }
    frm.dashboard.clear_headline();
    if (pending) frm.dashboard.set_headline_alert(__("Complete and save personal and employment details, then choose Actions > Activate & Send Login Invite."));
  },
  custom_sr_gender(frm) {
    return frm.set_value("gender", frm.doc.custom_sr_gender || null);
  },
  date_of_joining(frm) {
    if (frm.fields_dict.custom_sr_original_joining_date) {
      return frm.set_value("custom_sr_original_joining_date", frm.doc.date_of_joining);
    }
  },
  employee_number(frm) {
    const value = (frm.doc.employee_number || "").trim().toUpperCase();
    if (value !== frm.doc.employee_number) return frm.set_value("employee_number", value);
  },
});

// Activation is an explicit HR action, separate from ordinary Employee saves.
frappe.ui.form.on('Employee', {
  refresh(frm) {
    if(!frm.is_new() && (frappe.session.user==='Administrator' || frappe.user.has_role('Admin HRO') || frappe.user.has_role('HR HRO'))){
      frm.add_custom_button(__('Warnings & PIP'),()=>{
        window.location.href='/app/warnings-pip?employee='+encodeURIComponent(frm.doc.name);
      },__('View'));
    }
  }
});

frappe.ui.form.on('Employee', {
  async refresh(frm) {
    if(frm.is_new() || !frappe.boot.hro_company || !['Pending Onboarding','Active','On Leave'].includes(frm.doc.custom_sr_status))return;
    if(frappe.session.user!=='Administrator' && !frappe.user.has_role('Admin HRO') && !frappe.user.has_role('HR HRO'))return;
    const api='sr_hrms.services.employee_activation.';
    const name=frm.doc.name;
    const result=await frappe.call({method:api+'status',args:{name}});
    if(frm.doc.name!==name)return;
    const state=result.message;
    const esc=v=>frappe.utils.escape_html(String(v||''));
    frm.set_intro(__('Login invitation: ')+esc(state.delivery)+(state.email?' &middot; '+esc(state.email):'')+(state.last_login?' &middot; Last sign-in: '+esc(state.last_login):''),state.delivery==='Failed'?'red':'blue');
    const resend=!!state.invited_on;
    const label=resend?'Resend Login Invite':frm.doc.custom_sr_status==='Pending Onboarding'?'Activate & Send Login Invite':'Send Login Invite';
    frm.add_custom_button(__(label),()=>{
      if(frm.is_dirty()){frappe.msgprint(__('Save your employee changes first.'));return;}
      const dialog=new frappe.ui.Dialog({title:__(label),fields:[
        {fieldname:'notice',fieldtype:'HTML',options:'<p>Confirm the employee email below. Required onboarding details and documents must be complete. Login access starts on or after the joining date.</p><p>This action queues an email. Existing passwords are never displayed or emailed.</p>'},
        {fieldname:'email',label:__('Employee login email'),fieldtype:'Data',options:'Email',reqd:1,default:state.email,read_only:!!frm.doc.user_id}
      ],primary_action_label:__(label),primary_action:async values=>{
        dialog.get_primary_btn().prop('disabled',true);
        try{
          await frappe.call({method:api+'activate',type:'POST',args:{name,email:values.email,modified:frm.doc.modified,resend:resend?1:0},freeze:true,freeze_message:__('Preparing employee access...')});
          dialog.hide();await frm.reload_doc();frappe.show_alert({message:__('Login invitation queued. Check the invitation status for delivery.'),indicator:'green'});
        }catch(error){
          // frappe.call displays server validation messages; keep the dialog editable.
          if(!error?._server_messages && !error?.responseJSON?._server_messages){
            frappe.msgprint(__('Could not prepare employee access. Review the error and try again.'));
          }
        }finally{dialog.get_primary_btn().prop('disabled',false);}
      }});dialog.show();
    },__('Actions'));
  }
});
