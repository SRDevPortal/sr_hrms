const has_hr_profile_layout = frm => (frm.meta?.fields || []).some(field => field.fieldname === 'custom_sr_ui_profile_tab');
const employee_onboarding_hint = () => (frappe.boot.employee_owned_hrms_access || frappe.boot.employee_status_independent)
  ? __('Complete employee details and set employee status to Active. Someone with User account permissions enables the linked login separately.')
  : __('Complete and save personal and employment details, then choose Actions > Activate & Send Login Invite.');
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
    if (!frm.is_new() && (frappe.session.user === 'Administrator' || ['HR HRO', 'Admin HRO'].some(role => frappe.user.has_role(role)))) {
      const employee = frm.doc.name;
      frm.add_custom_button(__('Employee 360°'), () => frappe.set_route('employee-360', employee));
      frappe.db.get_value('Company', frm.doc.company, ['custom_sr_training_enabled', 'custom_sr_training_designation']).then(({message:cfg}) => {
        if (frm.doc.name !== employee || !cfg?.custom_sr_training_enabled || cfg.custom_sr_training_designation !== frm.doc.designation) return;
        frm.add_custom_button(__('Training record'), async () => {
          if (frm.is_dirty()) return frappe.msgprint(__('Save employee changes first.'));
          const result = await frappe.call({method:'sr_hrms.services.lifecycle_policy.enroll_training',
            args:{employee:frm.doc.name}, type:'POST'});
          frappe.set_route('Form', 'HR Employee Training', result.message);
        }, __('Actions'));
      });
    }
    if (frappe.boot.employee_owned_hrms_access) {
      if (!frm.is_new() && (frappe.boot.hrms_system_admin || ['HR HRO','Admin HRO'].some(role => frappe.user.has_role(role)))) {
        frm.add_custom_button(__('Change Linked Login'), () => {
          if (frm.is_dirty()) { frappe.msgprint(__('Save employee changes first.')); return; }
          const d = new frappe.ui.Dialog({title:__('Change Linked Login'), fields:[
            {fieldname:'email',fieldtype:'Data',options:'Email',label:__('Existing login email'),reqd:1},
            {fieldname:'reason',fieldtype:'Small Text',label:__('Reason'),reqd:1},
            {fieldtype:'HTML',options:'<p>The login must be enabled and unlinked. Previous HRMS access is removed; the replacement receives Employee access. Shared account settings stay unchanged.</p>'}
          ],primary_action_label:__('Link Login'),primary_action:async values=>{
            d.disable_primary_action();
            try { await frappe.call({method:'sr_hrms.services.employee_identity.link_login',type:'POST',args:{employee:frm.doc.name,email:values.email,reason:values.reason,modified:frm.doc.modified}}); d.hide(); await frm.reload_doc(); }
            finally { d.enable_primary_action(); }
          }}); d.show();
        },__('Actions'));
      }
      frm.dashboard.add_indicator(__('HRMS Access: {0}',[frm.doc.custom_sr_hrms_access || 'Employee']),'blue');
      frm.set_df_property('custom_sr_hrms_access','hidden',0);
      frm.set_df_property('custom_sr_hrms_access','read_only',1);
      if (!frm.is_new() && (frappe.boot.hrms_system_admin || frappe.boot.hro_user_type === 'Admin HRO')) {
        frm.add_custom_button(__('Change HRMS Access'), () => {
          const choices = ['Employee','HR','Admin'];
          const d = new frappe.ui.Dialog({title:__('Change HRMS Access'),fields:[
            {fieldname:'access',fieldtype:'Select',label:__('HRMS Access'),options:choices.join('\n'),default:frm.doc.custom_sr_hrms_access || 'Employee',reqd:1},
            {fieldtype:'HTML',options:'<p>Only HRMS access changes. Other apps and the shared login remain unchanged.</p>'}
          ],primary_action_label:__('Apply Access'),primary_action:async values=>{
            d.disable_primary_action();
            try {await frappe.call({method:'sr_hrms.services.employee_access.set_access',args:{employee:frm.doc.name,access:values.access,modified:frm.doc.modified}});d.hide();await frm.reload_doc();}
            finally {d.enable_primary_action();}
          }});d.show();
        },__('Actions'));
      }
    }
    if (frappe.boot.hrms_change_linked_access && !frappe.boot.employee_owned_hrms_access
        && frappe.boot.hro_user_type === 'Admin HRO'
        && !frm.is_new() && frm.doc.user_id && frm.doc.user_id !== frappe.session.user) {
      frm.add_custom_button(__('Change HRMS Access'), async () => {
        if (frm.is_dirty()) return frappe.msgprint(__('Save employee changes first.'));
        const args = {employee: frm.doc.name, modified: frm.doc.modified};
        const {message: current} = await frappe.call({
          method: 'sr_hrms.services.employee_access.linked_access', args,
        });
        if (frm.doc.name !== args.employee || frm.doc.modified !== args.modified) return;
        const dialog = new frappe.ui.Dialog({
          title: __('Change HRMS Access'),
          fields: [
            {fieldname: 'login', fieldtype: 'Data', label: __('Linked login'), read_only: 1, default: current.login},
            {fieldname: 'role', fieldtype: 'Select', label: __('HRMS Access'), reqd: 1,
              options: ['', 'Employee HRO', 'HR HRO', 'Admin HRO'], default: current.role},
          ],
          primary_action_label: __('Apply Access'),
          primary_action: async ({role}) => {
            dialog.disable_primary_action();
            try {
              await frappe.call({method: 'sr_hrms.services.employee_access.change_linked_access',
                type: 'POST', args: {...args, login: current.login, previous: current.role, role}});
              dialog.hide();
              frappe.show_alert({message: __('HRMS access updated'), indicator: 'green'});
            } finally { dialog.enable_primary_action(); }
          },
        });
        dialog.show();
      }, __('Actions'));
    }
    if (frm.doc.custom_sr_status === 'Pending Onboarding' && !has_hr_profile_layout(frm)) {
      frm.dashboard.set_headline_alert(employee_onboarding_hint());
    }
    if (frappe.boot.hro_company) {
      frm.set_df_property('user_id', 'hidden', 1);
      frm.set_df_property('custom_sr_original_joining_date', 'hidden', 1);
      frm.set_df_property('custom_sr_original_joining_date', 'reqd', 0);
      frm.set_df_property('date_of_joining', 'label', __('Joining Date'));
      frm.set_df_property('custom_sr_login_email', 'reqd', frm.is_new() ? 1 : 0);
      frm.set_df_property('custom_sr_login_email', 'read_only', frm.doc.user_id ? 1 : 0);
      frm.set_df_property('custom_sr_login_email', 'description', frm.doc.user_id
        ? __('Use Change Linked Login for identity changes. User account changes require separate User permissions.')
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
    frappe.msgprint({title: __('Employee login created'), message: (frappe.boot.employee_owned_hrms_access || frappe.boot.employee_status_independent)
      ? __('The linked login is disabled. Someone with User account permissions must enable it. Employee onboarding and attendance can continue separately.')
      : __('The employee can use Forgot Password on the login page to set their own password. No default password has been assigned.')});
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
    const canEditCode = frappe.session.user === 'Administrator' || frappe.boot.hrms_system_admin ||
      ['HR HRO', 'Admin HRO', 'HR Manager HRO'].some(role => frappe.user.has_role(role));
    frm.set_df_property("employee_number", "read_only", !frm.is_new() && !canEditCode);
    frm.set_df_property("employee_number", "description", 'HR or Admin can correct the Company Employee Code. It must be unique within the company and is required before activation.');
    frm.set_df_property("custom_sr_login_email", "read_only", !!frm.doc.user_id);
    frm.set_df_property("custom_sr_login_email", "reqd", frm.is_new());
    frm.trigger("custom_sr_status");
  },
  custom_sr_status(frm) {
    if (!has_hr_profile_layout(frm)) return;
    const pending = frm.doc.custom_sr_status === "Pending Onboarding";
    for (const field of ["date_of_birth", "date_of_joining", "gender", "employee_number"]) {
      frm.set_df_property(field, "reqd", !pending);
    }
    frm.dashboard.clear_headline();
    if (pending) frm.dashboard.set_headline_alert(employee_onboarding_hint());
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
    if((frappe.boot.employee_owned_hrms_access || frappe.boot.employee_status_independent) && !frappe.boot.hrms_system_admin)return;
    if(frappe.boot.employee_status_independent && (frm.doc.custom_sr_status==='Pending Onboarding' || !frm.doc.user_id))return;
    if(frm.is_new() || !frappe.boot.hro_company || !['Pending Onboarding','Active','On Leave'].includes(frm.doc.custom_sr_status))return;
    if(!frappe.boot.hrms_system_admin && frappe.session.user!=='Administrator' && !frappe.user.has_role('Admin HRO') && !frappe.user.has_role('HR HRO'))return;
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

// One employee, one tab, one save for the three existing assignment workflows.
frappe.ui.form.on('Employee', {
  refresh(frm) { render_work_leave_assignment(frm); },
});

function render_work_leave_assignment(frm) {
  const field = frm.fields_dict.custom_sr_work_leave_panel;
  if (!field) return;
  const allowed = ['HR HRO', 'Admin HRO', 'HR Manager HRO'].some(role => frappe.user.has_role(role)) || frappe.session.user === 'Administrator';
  frm.toggle_display('custom_sr_work_leave_tab', allowed);
  if (!allowed) return;
  const generation = (frm.__work_leave_generation || 0) + 1;
  frm.__work_leave_generation = generation;
  field.$wrapper.empty();
  if (frm.is_new()) {
    field.$wrapper.text(__('Save the employee first, then assign working days, shift and leave policy here.'));
    return;
  }
  const container = $('<div class="employee-work-leave"></div>').appendTo(field.$wrapper);
  $('<p></p>').text(__('Choose working days, shift timing and leave policy for this employee. Save all three assignments together.')).appendTo(container);
  const inputs = $('<div></div>').appendTo(container);
  const status = $('<p role="status" class="text-muted"></p>').appendTo(container);
  const button = $('<button type="button" class="btn btn-primary"></button>').text(__('Save assignments')).appendTo(container);
  let group, request = 0, loading = false;
  const setDisabled = disabled => {
    button.prop('disabled', disabled);
    for (const name of ['work_schedule', 'shift_type', 'leave_policy']) {
      if (group) group.get_field(name).$input.prop('disabled', disabled);
    }
  };
  const load = async () => {
    const day = group.get_value('effective_from');
    const token = ++request;
    loading = true; setDisabled(true); status.text(__('Loading assignments...'));
    try {
      const {message} = await frappe.call('sr_hrms.services.employee_work_assignment.current', {
        employee: frm.doc.name, effective_from: day,
      });
      if (token !== request || generation !== frm.__work_leave_generation) return;
      for (const name of ['work_schedule', 'shift_type', 'leave_policy']) {
        if (group.get_value(name) || message[name]) await group.set_value(name, message[name] || null);
      }
      status.text(__('Showing assignments effective on the selected start date.'));
    } catch (error) {
      if (token === request) status.text(__('Could not load assignments. Re-select the start date to retry.'));
    } finally {
      if (token === request && generation === frm.__work_leave_generation) { loading = false; setDisabled(false); }
    }
  };
  group = new frappe.ui.FieldGroup({body: inputs[0], fields: [
    {fieldname: 'effective_from', fieldtype: 'Date', label: __('Effective from'), reqd: 1,
      default: frappe.datetime.get_today(), onchange() { if (group) load(); }},
    {fieldname: 'effective_to', fieldtype: 'Date', label: __('Effective until (optional)')},
    {fieldname: 'work_schedule', fieldtype: 'Link', options: 'Work Schedule', label: __('Working days / Weekly off'), reqd: 1,
      get_query: () => ({filters: {company: frm.doc.company, disabled: 0}})},
    {fieldname: 'shift_type', fieldtype: 'Link', options: 'Shift Type', label: __('Shift timing'), reqd: 1,
      get_query: () => ({filters: {company: frm.doc.company, disabled: 0}})},
    {fieldname: 'leave_policy', fieldtype: 'Link', options: 'Leave Policy', label: __('Leave policy'), reqd: 1,
      get_query: () => ({filters: {company: frm.doc.company, disabled: 0}})},
  ]});
  group.make();
  button.on('click', async () => {
    if (loading) return;
    if (frm.is_dirty()) return frappe.msgprint(__('Save your employee changes before saving assignments.'));
    const values = group.get_values();
    if (!values) return;
    loading = true; setDisabled(true);
    try {
      await frappe.call({method: 'sr_hrms.services.employee_work_assignment.save',
        args: {employee: frm.doc.name, ...values}, freeze: true});
      if (generation === frm.__work_leave_generation) status.text(__('Working days, shift and leave policy assignments saved.'));
      frappe.show_alert({message: __('All three assignments saved'), indicator: 'green'});
    } finally { loading = false; setDisabled(false); }
  });
  load();
}

// Mirror the Employee controller's format check without changing the saved value.
function employee_ifsc_hint(frm) {
  const layout = $(frm.layout.wrapper);
  layout.children('.er-bank-note').remove();
  const field = frm.fields_dict.custom_sr_ifsc;
  if (!field || !layout.children('.er-summary').length) return;
  const input = field.$input;
  field.$wrapper.find('.er-ifsc-error').remove();
  field.$wrapper.removeClass('er-invalid');
  const tab = layout.find('.form-tabs [data-fieldname="custom_sr_ui_payment_tab"]');
  if (
    !frm.get_perm(field.df.permlevel || 0, 'read') ||
    field.df.hidden ||
    field.df.hidden_due_to_dependency ||
    field.$wrapper.closest('.hide-control,.hide').length ||
    !tab.is(':visible')
  )
    return;
  const raw = frm.doc.custom_sr_ifsc;
  if (!raw || /^[A-Z]{4}0[A-Z0-9]{6}$/.test(raw.replace(/ /g, '').toUpperCase())) return;
  const note = $('<div class="er-bank-note" role="status">').insertAfter(layout.children('.er-summary'));
  $('<span>').text(__('The IFSC format needs correction before you can save this record.')).appendTo(note);
  $('<button type="button" class="btn btn-default">')
    .text(__('Review IFSC'))
    .appendTo(note)
    .on('click', () => {
      const focus = () => {
        field.$wrapper[0].scrollIntoView({ block: 'center' });
        input?.trigger('focus');
      };
      if (tab.hasClass('active')) focus();
      else tab.one('shown.bs.tab', focus).trigger('click');
    });
  field.$wrapper.addClass('er-invalid');
  $('<small class="er-ifsc-error">')
    .text(__('Enter four letters, the digit 0, then six letters or digits.'))
    .appendTo(field.$wrapper);
}

// Reuse the Employee controls so permissions, field dependencies and saves stay native.
function employee_record_summary(frm) {
  const card = $(frm.layout.wrapper).children('.er-summary');
  if (!card.length) return;
  const value = (key) => {
    const df = frm.fields_dict[key]?.df;
    return df && !df.hidden && !df.hidden_due_to_dependency && frm.get_perm(df.permlevel || 0, 'read')
      ? frm.doc[key]
      : null;
  };
  const name =
    ['first_name', 'middle_name', 'last_name'].map(value).filter(Boolean).join(' ') || value('employee_name');
  const initials = (name || '')
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => word.charAt(0))
    .join('');
  card.find('.er-initials').text(initials.toUpperCase() || '+');
  card.find('.er-name').text(name || __('New employee'));
  card
    .find('.er-meta')
    .text(
      [value('employee_number'), frm.is_new() ? null : frm.doc.name, value('company')]
        .filter(Boolean)
        .join(' · ')
    );
  const joined = value('date_of_joining');
  card.find('.er-department').text(value('department') || '—');
  card.find('.er-position').text(value('designation') || '—');
  card.find('.er-joined').text(joined ? frappe.datetime.str_to_user(joined) : '—');
}

frappe.ui.form.on('Employee', {
  refresh(frm) {
    if (!has_hr_profile_layout(frm)) return;
    const page = $(frm.page.wrapper);
    if (!page.hasClass('er-page') && window.innerWidth >= 992) frm.page.sidebar.hide();
    page.addClass('er-page');
    const layout = $(frm.layout.wrapper);
    layout.children('.er-summary').remove();
    const card = $(
      '<section class="er-summary"><span class="er-initials" aria-hidden="true"></span><div class="er-identity"><strong class="er-name"></strong><small class="er-meta"></small></div></section>'
    );
    for (const [key, label] of [
      ['department', 'Department'],
      ['position', 'Designation'],
      ['joined', 'Joining date'],
    ]) {
      const group = $('<div class="er-detail">').appendTo(card);
      $('<small>').text(__(label)).appendTo(group);
      $('<b>')
        .addClass('er-' + key)
        .appendTo(group);
    }
    layout.prepend(card);
    employee_record_summary(frm);
    employee_ifsc_hint(frm);
    const help = layout.children('.hr-simple-form-help');
    if (!frm.is_new()) {
      help.find('strong').text(__('Employee record'));
      help
        .find('p')
        .text(
          __(
            'Save changes to update this employee. Work and leave assignments have their own Save assignments button.'
          )
        );
    }
    const tabs = {
      custom_sr_ui_payment_tab: 'Bank & statutory',
      custom_sr_ui_family_tab: 'Family & background',
      custom_sr_work_leave_tab: 'Work & leave',
    };
    for (const [key, label] of Object.entries(tabs)) {
      layout.find('.form-tabs button[data-fieldname="' + key + '"]').text(__(label));
    }
    frm.set_df_property(
      'employee_number',
      'description',
      __('Unique within the company. Required for activation.')
    );
  },
  custom_sr_ifsc: employee_ifsc_hint,
  first_name: employee_record_summary,
  middle_name: employee_record_summary,
  last_name: employee_record_summary,
  employee_number: employee_record_summary,
  company: employee_record_summary,
  department: employee_record_summary,
  designation: employee_record_summary,
  date_of_joining: employee_record_summary,
});
