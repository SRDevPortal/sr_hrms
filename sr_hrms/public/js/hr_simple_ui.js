// Task guidance for HR HRO/Admin HRO only. Existing workflows and permissions stay authoritative.
(() => {
  const manager = () => frappe.boot?.hro_company && ["HR HRO", "Admin HRO"].includes(frappe.boot.hro_user_type);
  const escape = value => frappe.utils.escape_html(String(value));
  const icons = {
    people: '<circle cx="9" cy="8" r="3"/><path d="M3 21v-3a6 6 0 0 1 12 0v3M17 5a3 3 0 0 1 0 6m1 4a5 5 0 0 1 3 5"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 11h18m-13 5h2m4 0h2"/>',
    check: '<rect x="4" y="4" width="16" height="17" rx="3"/><path d="M9 3h6v3H9zm-1 11 3 3 5-6"/>',
    money: '<rect x="2" y="5" width="20" height="14" rx="3"/><circle cx="12" cy="12" r="3"/><path d="M6 12h.01M18 12h.01"/>',
    chart: '<path d="M4 3v18h17M8 16v-4m5 4V8m5 8V5"/>',
    settings: '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/>',
  };
  // Intrinsic dimensions prevent the browser's 300x150 SVG fallback while CSS loads.
  const icon = name => `<svg class="hr-dashboard-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${icons[name] || icons.check}</svg>`;
  function taskCard([label, hint, destination]) {
    destination = sr_hrms.hro_route(destination);
    const type = /payroll|salary/.test(destination) ? 'money' : /employee|people/.test(destination) ? 'people' : /report/.test(destination) ? 'chart' : /setup/.test(destination) ? 'settings' : /holiday|attendance/.test(destination) ? 'calendar' : 'check';
    return `<a class="hr-simple-task" href="/app/${destination}"><span class="hr-task-icon" aria-hidden="true">${icon(type)}</span><div class="hr-task-copy"><strong>${escape(__(label))}</strong><span class="hr-task-description">${escape(__(hint))}</span></div><span class="hr-task-arrow" aria-hidden="true">&#8599;</span></a>`;
  }
  const tasks = {
    people: ["Employees & joining", "Create the employee first, then complete their work, leave and salary setup.", [
      ["Employees", "Add a new joiner or update an employee record", "employee"],
      ["Assign working days", "Choose weekly offs and the work schedule", "work-schedule-assignment-hro"],
      ["Assign shift timings", "Set the employee's daily start and end time", "shift-assignment-hro"],
      ["Assign leave policy", "Link the employee to the company leave rules", "leave-policy-assignment-hro"],
      ["Set employee salary", "Set salary, payment method, PF and TDS", "salary-structure-assignment-hro"],
      ["Review profile changes", "Review employee requests to change their details", "employee-profile-change-request-hro"],
      ["Manage employee exits", "Complete clearance and final settlement", "employee-exit-hro"],
    ]],
    attendance: ["Attendance HRO & working hours", "Check today's attendance, review requests, then process attendance for payroll.", [
      ["Mark attendance", "Review and mark employee attendance in a table", "mark-attendance-hro"],
      ["Who is present today?", "See present, on leave and not checked in separately", "todays-attendance-hro"],
      ["Absence", "Request or review WFH, Party, DH, NH and leave", "absence-hro"],
      ["Correct attendance", "Review missed punches and correction requests", "attendance-regularization-hro"],
      ["View punch records", "Check recorded in and out times", "employee-checkin-hro"],
      ["View daily attendance", "Check final daily attendance records", "attendance"],
      ["Process attendance", "Open a period to process and review attendance", "attendance-period-hro"],
    ]],
    leave: ["Leave & holidays", "Review leave requests and balances. Company HRO holidays are available to everyone.", [
      ["Review leave requests", "Open an application and check dates and balance", "leave-application-hro"],
      ["View holidays", "See upcoming company holidays", "holiday-calendar-hro"],
      ["Leave allocations", "Review each employee's allocated leave", "leave-allocation-hro"],
      ["Monthly leave credits", "Review leave earned through monthly accrual", "leave-accrual-hro"],
      ["Monthly leave closing", "Review encashment, carry forward and monthly balances", "monthly-leave-closing-hro"],
      ["Comp-off & holiday work", "Mark extra work and approve employee benefits", "comp-off-manager-hro"],
      ["Adjust leave balance", "Record a correction with a clear reason", "leave-balance-adjustment-hro"],
    ]],
    payroll: ["Monthly salary", "Set up salary and deductions first. Review attendance before calculating monthly payslips.", [
      ["1. Set employee salary", "Set salary, payment method, deductions and start date", "salary-structure-assignment-hro"],
      ["2. Add monthly adjustments", "Record approved extra earnings or deductions", "payroll-variable-input-hro"],
      ["3. Run monthly payroll", "Calculate, generate and review salary slips", "payroll-entry-hro"],
      ["View salary slips", "Review earnings, deductions and take-home pay", "salary-slip-hro"],
      ["Final settlement", "Complete employee clearance and exit settlement", "employee-exit-hro"],
    ]],
    setup: ["Company HRO rules & setup", "These are shared company settings. For a new employee, use Employees & joining instead.", [
      ["Departments", "Maintain the teams employees belong to", "department"],
      ["Job titles", "Maintain employee designations", "designation"],
      ["Working days & weekly offs", "Maintain work schedule templates", "work-schedule-hro"],
      ["Shift timings", "Maintain daily working hours", "shift-type-hro"],
      ["Holiday HRO lists", "Maintain the holidays used by schedules", "holiday-list-hro"],
      ["HR Policy Settings HRO", "Versioned leave, encashment and comp-off rules", "hr-policy-settings-hro"],
      ["Leave policies", "Maintain leave entitlement and monthly credit rules", "leave-policy-hro"],
      ["Salary templates", "Maintain earnings and deductions in salary structures", "salary-structure-hro"],
      ["Payroll settings", "Review company payroll calculation settings", "company-payroll-settings-hro"],
    ]],
    reports: ["HR HRO reports", "Choose the report you need below. Set the date range, then review or export the results.", []],
    home: ["What would you like to do?", "Choose a daily task below, or use the HR HRO Menu to open a section.", [
      ["Add or manage employees", "Joining, employee details and assignments", "people-operations-hro"],
      ["Check today's attendance", "Present, on leave and not checked in", "todays-attendance-hro"],
      ["Absence requests", "Review WFH, Party, DH, NH and leave requests", "absence-hro"],
      ["Review attendance corrections", "Resolve missing punches and attendance issues", "attendance-regularization-hro"],
      ["Prepare monthly salary", "Salary setup, payroll and payslips", "payroll-operations-hro"],
      ["View company holidays", "Check the holiday calendar", "holiday-calendar-hro"],
      ["Open HR HRO reports", "Review attendance, leave and payroll reports", "hr-reports-hro"],
      ["Company HRO rules & setup", "Departments, schedules, leave and salary rules", "hr-setup-hro"],
    ]],
  };
  const workspaceKeys = {"hr-home-hro": "home", "people-operations-hro": "people", "attendance-operations-hro": "attendance", "leave-operations-hro": "leave", "payroll-operations-hro": "payroll", "hr-setup-hro": "setup", "hr-reports-hro": "reports"};
  // Each workspace keeps its original destinations, grouped around everyday tasks.
  const workspaceSections = {
    attendance: [
      ['Today & requests', 'Mark attendance and review the requests that need your attention.', [0,1,2,3]],
      ['Records & period closing', 'Check punches and daily records before closing attendance.', [4,5,6, ['Processing history','Review attendance processing results and errors','attendance-processing-log-hro']]],
      ['Attendance HRO devices', 'Manage devices, employee IDs and synchronisation.', [
        ['Attendance HRO devices','Review connected biometric devices','attendance-device-hro'],
        ['Employee HRO device IDs','Connect device users to employee records','employee-biometric-mapping-hro'],
        ['Device sync history','Investigate missing punches and sync errors','device-sync-log-hro']]],
    ],
    leave: [
      ['Requests & holidays', 'Review time off and holiday work benefits.', [0,1,5]],
      ['Balances & monthly closing', 'Review credits, available leave and month-end adjustments.', [2,3,4,6,
        ['Employee HRO leave balance','Compare employee leave balances in one report','query-report/Employee HRO%20Leave%20Balance']]],
      ['Comp-off records', 'Track employee requests and the history of earned or used credits.', [
        ['Comp-off requests','View submitted requests and their approval status','comp-off-request-hro'],
        ['Comp-off credit history','Review credit, usage and expiry records','comp-off-ledger-entry-hro']]],
    ],
    payroll: [
      ['Employee HRO salary setup', 'Set agreed salary and payment details before running payroll.', [0,
        ['Employee HRO records','Review the employee details used for payroll','employee']]],
      ['Prepare & run payroll', 'Check readiness and attendance, then calculate monthly salaries.', [
        ['Check payroll readiness','Find missing setup before calculating salary','query-report/Payroll%20Readiness'],
        ['Review attendance periods','Review and close the attendance period','attendance-period-hro'],1,2,3,4]],
      ['Payroll rules & tax', 'Maintain shared calculations and employee tax information.', [
        ['Payroll settings','Review company payroll calculation settings','company-payroll-settings-hro'],
        ['Payroll rules','Maintain effective calculation rules','payroll-rule-hro'],
        ['Tax declarations','Review employee tax declarations','payroll-tax-declaration-hro']]],
    ],
    setup: [
      ['Organization', 'Maintain the shared details used in employee records.', [0,1,
        ['Work locations','Maintain offices and work locations','work-location-hro'],
        ['Employment types','Maintain employment categories','employment-type-hro'],
        ['Employee HRO grades','Maintain employee grades and levels','employee-grade-hro']]],
      ['Attendance HRO & holidays', 'Define when and where employees work.', [2,3,4,
        ['Attendance HRO rules','Maintain working-hour and attendance policies','attendance-policy-hro'],
        ['Attendance HRO devices','Set up biometric attendance devices','attendance-device-hro']]],
      ['Leave & benefits', 'Review company policy, leave types and entitlement periods.', [5,6,
        ['Leave types','Maintain Sick, Casual and other leave categories','leave-type-hro'],
        ['Leave periods','Maintain the dates of each leave year','leave-period-hro']]],
      ['Salary rules', 'Maintain the templates and periods used for payroll.', [7,8,
        ['Salary components','Maintain earning and deduction components','salary-component-hro'],
        ['Payroll periods','Maintain monthly salary calculation periods','payroll-period-hro'],
        ['Check payroll readiness','Review missing employee payroll setup','query-report/Payroll%20Readiness']]],
      ['Employee HRO assignments', 'Apply company settings to individual employees.', [
        ['Employees','Review employee records','employee'],
        ['Working day assignments','Assign a work schedule to employees','work-schedule-assignment-hro'],
        ['Shift assignments','Assign daily work timings','shift-assignment-hro'],
        ['Leave policy assignments','Assign employee leave entitlement','leave-policy-assignment-hro'],
        ['Leave allocations','Review allocated employee leave','leave-allocation-hro'],
        ['Salary & payment setup','Set salary, payment method and deductions','salary-structure-assignment-hro']]],
    ],
    reports: [
      ['Operational reports', 'Review balances and payroll readiness, then export the results.', [
        ['Employee HRO leave balance','Review leave balances across employees','query-report/Employee HRO%20Leave%20Balance'],
        ['Payroll readiness','Find missing setup before processing payroll','query-report/Payroll%20Readiness']]],
      ['History & audit records', 'Trace changes or investigate a processing issue.', [
        ['Leave balance history','Review leave credits, usage and corrections','leave-ledger-entry-hro'],
        ['Comp-off credit history','Review earned, used and expired credits','comp-off-ledger-entry-hro'],
        ['Attendance HRO processing history','Review processing results and errors','attendance-processing-log-hro'],
        ['Device sync history','Review device synchronisation results','device-sync-log-hro']]],
    ],
  };
  function renderTaskSections(panel, sections, links) {
    for (const [heading, description, items] of sections) {
      const section = $('<section class="bp-people-section"><header></header><div class="hr-simple-task-grid"></div></section>');
      section.find('header').append($('<h3></h3>').text(__(heading)), $('<p></p>').text(__(description)));
      items.forEach(item => section.find('.hr-simple-task-grid').append(taskCard(typeof item === 'number' ? links[item] : item)));
      panel.append(section);
    }
  }
  window.buopsoNavigation = {tasks, workspaceKeys};
  const guides = {
    "Employee HRO": ["Add an employee", "Enter personal and employment details plus the login email. Save to create the Employee HRO login automatically. Then complete schedule, shift, leave policy and salary setup.", "people"],
    "Work Schedule Assignment HRO": ["Assign working days", "Select the employee and work schedule. Start Date is when it applies; leave End Date blank if it continues. The work schedule determines working days and weekly offs.", "people"],
    "Shift Assignment HRO": ["Assign shift timings", "Select the employee and shift. Choose when these timings start. Leave the end date blank for an ongoing assignment.", "people"],
    "Leave Policy Assignment HRO": ["Assign leave rules", "Select the employee and leave policy, then enter the dates it applies. Leave allocations and monthly earned credits can be reviewed under Leave & holidays.", "leave"],
    "Leave Allocation HRO": ["Review leave entitlement", "Select the employee, leave type and entitlement period. Check existing allocations before adding another. Monthly credits follow the configured leave policy.", "leave"],
    "Leave Application HRO": ["Review an employee's leave", "Check the requested dates, leave type, calculated days and available balance. Use the action buttons to approve or reject a submitted request.", "leave"],
    "Leave Balance Adjustment HRO": ["Correct a leave balance", "Select the employee and leave type, enter the adjustment and explain why. Review carefully before applying the correction.", "leave"],
    "Leave Accrual HRO": ["Monthly leave credits", "Each row shows leave added for one employee, one month and one leave type. Sick and Casual leave appear separately. Credits are created automatically after a completed eligible month; this is not the remaining balance.", "leave"],
    "Attendance Request HRO": ["Review a working arrangement", "Check the employee, dates and requested work arrangement. Save changes before using the available approval actions.", "attendance"],
    "Attendance Regularization HRO": ["Correct a missed or incorrect punch", "Check the attendance date, requested in/out times and employee's reason. Approve only after reviewing the details.", "attendance"],
    "Attendance HRO": ["Review daily attendance", "Check the employee, date, attendance status and working hours. For a correction request, use Correct attendance in the attendance workspace.", "attendance"],
    "Employee Checkin HRO": ["Employee HRO punch record", "This is an in/out punch, not the final daily attendance. Check the employee and timestamp; attendance processing uses these records.", "attendance"],
    "Attendance Period HRO": ["Process attendance for a date range", "Choose the attendance dates, save, then use the available processing actions. Review errors and daily attendance before locking the period.", "attendance"],
    "Employee Biometric Mapping HRO": ["Link a device user to an employee", "Choose the employee and device, then enter the same user ID used on the attendance device. Check it carefully to avoid assigning punches to the wrong person.", "attendance"],
    "Comp Off Request HRO": ["Review holiday work benefits", "Company HRO settings decide the benefit: comp-off leave or double pay. Check worked days and approve. Double pay adds one extra daily wage to payroll; normal pay is already included.", "leave"],
    "Employee Profile Change Request HRO": ["Review a personal-details change", "Review the requested change. Approval alone does not update the employee record: update the Employee HRO, then mark the request Applied.", "people"],
    "Employee Exit HRO": ["Clearance and final settlement", "Confirm the last working date, complete clearance, link the submitted final-month payslip, then review settlement. Record payment only after it has actually happened.", "people"],
    "Salary Structure Assignment HRO": ["Set an employee's salary", "Choose the salary template, agreed amount and start date. Save, then follow the approval message below. Advanced options are for employee-specific exceptions.", "payroll"],
    "Employee Payroll Profile HRO": ["Set payment and deductions", "Select the payment method and applicable deductions. Amount fields appear when the corresponding deduction is enabled. Use values confirmed by payroll/accounts.", "payroll"],
    "Payroll Variable Input HRO": ["Add a monthly salary adjustment", "Select the employee, payroll period and salary component. Enter the approved amount and reason, then follow the available workflow actions.", "payroll"],
    "Payroll Tax Declaration HRO": ["Review employee tax information", "Select the employee and tax period. Record the declaration and supporting details, then follow the approval workflow.", "payroll"],
    "Payroll Entry HRO": ["Run monthly payroll", "Save the payroll period and employee selection. Calculate salary days, generate salary slips, review and submit payroll. Mark paid only after actual payment.", "payroll"],
    "Salary Slip HRO": ["Review the employee's payslip", "Check paid days, earnings, deductions and take-home pay. Review the payroll workflow status before treating this as a final payslip.", "payroll"],
    "Work Schedule HRO": ["Set working days and weekly offs", "Define the company's working pattern and holidays here. Then assign this schedule to employees using Work Schedule Assignment HRO.", "setup"],
    "Shift Type HRO": ["Set daily work timings", "Enter shift start and end times and applicable rules. Use Shift Assignment HRO to apply these timings to an employee.", "setup"],
    "Leave Policy HRO": ["Set leave entitlement rules", "Configure leave types, entitlement and monthly credit rules. Assign the policy to employees to use these rules.", "setup"],
    "Holiday List HRO": ["Maintain company holidays", "Check the year and holiday dates. Use the Holiday HRO Calendar to view holidays and link the list to the appropriate work schedule.", "setup"],
    "Salary Structure HRO": ["Maintain a salary breakup template", "Review the earnings and deduction components. Use Salary Structure Assignment HRO to apply a template and agreed salary to an employee.", "setup"],
    "Department HRO": ["Maintain employee teams", "Add the department name used in employee records. Reuse an existing department where possible.", "setup"],
    "Designation HRO": ["Maintain job titles", "Add the job title used in employee records. Reuse an existing designation where possible.", "setup"],
    "Work Location HRO": ["Maintain office locations", "Add the location used in employee records and work arrangements.", "setup"],
    "Employment Type HRO": ["Maintain employment types", "Define employment categories such as full-time or contract for employee records.", "setup"],
    "Employee Grade HRO": ["Maintain employee grades", "Define the company grades used to group employee roles or levels.", "setup"],
    "Attendance Policy HRO": ["Maintain attendance rules", "Review working-hour and attendance rules before applying this policy to a work schedule.", "setup"],
    "Attendance Device HRO": ["Set up an attendance device", "Enter the device details used by your integration. Use employee biometric mappings to match device users to employees.", "attendance"],
    "Device Sync Log HRO": ["Review device synchronisation", "Check the sync result and error details when attendance punches have not reached SR HRMS.", "attendance"],
    "Attendance Processing Log HRO": ["Review attendance processing", "Check the processing result and errors. Correct missing setup or punches before processing again.", "attendance"],
    "Leave Type HRO": ["Maintain leave categories", "Define leave categories such as Sick Leave or Casual Leave. Entitlement is configured separately in the leave policy.", "setup"],
    "Leave Period HRO": ["Maintain a leave year or period", "Check the start and end dates used for leave records and period closure.", "leave"],
    "Leave Ledger Entry HRO": ["Review leave balance history", "This record explains a leave credit or debit. Use Leave Balance Adjustment HRO for a correction instead of changing history.", "leave"],
    "Comp Off Ledger Entry HRO": ["Review compensatory leave history", "Check how approved extra work and compensatory leave have affected the employee's balance.", "leave"],
    "Salary Component HRO": ["Maintain salary earning and deduction types", "Define a component such as Basic or a deduction, then include it in the appropriate salary structure and rules.", "setup"],
    "Company Payroll Settings HRO": ["Maintain company payroll rules", "Review these shared calculation settings with payroll/accounts. Employee HRO-specific salary amounts belong in Salary Structure Assignment HRO.", "setup"],
    "Payroll Rule HRO": ["Maintain a payroll calculation rule", "Review the rule, effective dates and approval status before using it in payroll. These settings affect salary calculations.", "setup"],
    "Payroll Period HRO": ["Maintain the salary calculation period", "Choose the dates covered by the payroll period. Use Payroll Entry HRO to calculate employee salary slips for the period.", "payroll"],
  };
  for (const [doctype, [title, description, group]] of Object.entries(guides)) {
    frappe.ui.form.on(doctype, {
      refresh(frm) {
        const wrapper = $(frm.layout.wrapper);
        wrapper.children('.hr-simple-form-help').remove();
        if (!manager()) return;
        const route = Object.keys(workspaceKeys).find(key => workspaceKeys[key] === group);
        $('<aside class="hr-simple-form-help" aria-label="Form help"></aside>')
          .append($('<strong></strong>').text(__(title)))
          .append($('<p></p>').text(__(description)))
          .append($('<a></a>').attr('href', '/app/' + sr_hrms.hro_route(route)).text(__('Open related HR HRO tasks')))
          .prependTo(wrapper);
        if (["Work Schedule Assignment HRO", "Shift Assignment HRO", "Leave Policy Assignment HRO"].includes(doctype)) {
          frm.set_df_property('from_date', 'label', __('Start Date'));
          frm.set_df_property('to_date', 'label', __('End Date (optional)'));
          frm.set_df_property('to_date', 'description', __('Leave blank for an ongoing assignment.'));
        }
        if (doctype === 'Work Schedule Assignment HRO') {
          // Default Individual is already defined on the DocType; preserve imported provenance.
          frm.set_df_property('assignment_source', 'hidden', frm.is_new() || frm.doc.assignment_source === 'Individual' ? 1 : 0);
          frm.set_df_property('assignment_source', 'read_only', 1);
        }
      },
    });
  }
  function renderWorkspace() {
    if (!sr_hrms.is_hro_route()) {
      document.body.classList.remove('hr-simple-manager', 'hr-simple-home');
      return;
    }
    installBreadcrumbs();
    if (frappe.boot?.hro_company && frappe.boot.hro_user_type === 'Employee HRO') {
      renderEmployeeHome();
      return;
    }
    if (!manager()) return;
    document.body.classList.add('hr-simple-manager');
    const sidebarLabels = {
      'HR Home HRO': 'HR Home HRO', 'People Operations HRO': 'Employees',
      'Attendance Operations HRO': 'Attendance HRO', 'Leave Operations HRO': 'Leave & Holidays',
      'Payroll Operations HRO': 'Salary & Payroll', 'HR Reports HRO': 'Reports', 'HR Setup HRO': 'Company HRO Setup',
    };
    for (const [name, label] of Object.entries(sidebarLabels)) {
      const item = $('.desk-sidebar .sidebar-item-container').filter((_, el) => el.getAttribute('item-name') === name);
      const anchor = item.children('.desk-sidebar-item').find('a.item-anchor').first();
      const text = anchor.find('.sidebar-item-label');
      if (text.length && text.text().trim() !== label) text.text(__(label));
      if (anchor.attr('title') !== label) anchor.attr('title', label);
    }
    const section = $('.desk-sidebar [data-title="Public"] > .standard-sidebar-label .section-title');
    if (section.length && section.text().trim() !== 'HR HRO Menu') section.text(__('HR HRO Menu'));
    const route = frappe.get_route() || [];
    if (route[0] === 'List' && guides[route[1]]) {
      const main = $('.page-container:visible .layout-main-section').first();
      if (!main.length || main.children('.hr-simple-list-help').length) return;
      const [title, description, group] = guides[route[1]];
      const destination = Object.keys(workspaceKeys).find(key => workspaceKeys[key] === group);
      $('<aside class="hr-simple-form-help hr-simple-list-help" aria-label="List help"></aside>')
        .append($('<strong></strong>').text(__(title)))
        .append($('<p></p>').text(__(route[1] === 'Leave Accrual HRO' ? description : 'Open a record below to review its details. Use the filters to find the employee, date or status you need.')))
        .append($('<a></a>').attr('href', '/app/' + sr_hrms.hro_route(destination)).text(__('Open related HR HRO tasks')))
        .prependTo(main);
      return;
    }
    if (route[0] !== 'Workspaces') return;
    const key = String(route[1] || '').toLowerCase().replace(/ /g, '-');
    document.body.classList.toggle('hr-simple-home', key === 'hr-home-hro');
    const group = tasks[workspaceKeys[key]];
    if (!group) return;
    const main = $('.page-container:visible .layout-main-section').first();
    if (!main.length || main.children('.hr-simple-tasks').length) return;
    const [title, subtitle, links] = group;
    const panel = $(`<section class="hr-simple-tasks" aria-label="HR HRO task shortcuts"><h2>${escape(__(title))}</h2><p>${escape(__(subtitle))}</p><div class="hr-simple-task-grid"></div></section>`);
    if (key === 'hr-home-hro') {
      panel.empty().addClass('hr-home-dashboard');
      panel.append(`<header class="hr-dashboard-header"><div><div class="hr-eyebrow">${frappe.utils.escape_html(frappe.boot.hro_company || "SR HRMS")} / HUMAN RESOURCES</div><h2>Your HR HRO workspace</h2><p>Everything you need to take care of your team.</p></div><a class="hr-primary-action" href="/app/employee-hro">${icon('people')}<span>Manage employees</span></a></header>`);
      const daily = $('<section class="hr-dashboard-section"><div class="hr-section-heading"><h3>Daily work</h3><span>Attendance HRO and requests</span></div><div class="hr-simple-task-grid hr-daily-grid"></div></section>');
      [1, 2, 3].forEach(index => daily.find('.hr-simple-task-grid').append(taskCard(links[index])));
      panel.append(daily);
      const manage = $('<section class="hr-dashboard-section"><div class="hr-section-heading"><h3>Manage your team</h3><span>People, salary and company rules</span></div><div class="hr-simple-task-grid"></div></section>');
      [0, 4, 5, 6, 7].forEach(index => manage.find('.hr-simple-task-grid').append(taskCard(links[index])));
      panel.append(manage);
      if (frappe.boot.hro_user_type === 'Admin HRO') {
        panel.find('.hr-dashboard-header h2').text(__('Your admin workspace'));
        const admin = $('<section class="hr-dashboard-section hr-admin-tools"><div class="hr-section-heading"><h3>Administration</h3><span>Access and company details</span></div><div class="hr-simple-task-grid"></div></section>');
        admin.find('.hr-simple-task-grid').append(taskCard(['Manage users','Create HR HRO/Admin HRO accounts, reset passwords and manage sign-in access','manage-users-hro']));
        admin.find('.hr-simple-task-grid').append(taskCard(['Company HRO settings','Manage your company profile','company/' + encodeURIComponent(frappe.boot.hro_company)]));
        panel.find('.hr-dashboard-header').after(admin);
      }
    } else if (key === 'people-operations-hro') {
      panel.empty().addClass('bp-people-workspace');
      panel.append(`<header class="bp-people-header"><div><span class="bp-people-eyebrow">PEOPLE OPERATIONS</span><h2>Employees & joining</h2><p>Manage employee records and give every new joiner a complete setup.</p></div><button type="button" class="btn btn-primary bp-add-employee">${icon('people')} Add employee</button></header>`);
      panel.find('.bp-add-employee').on('click',()=>frappe.new_doc('Employee HRO'));
      const records=$('<section class="bp-people-section"><header><h3>Employee HRO records</h3><p>Keep details up to date and manage changes throughout employment.</p></header><div class="hr-simple-task-grid bp-people-records"></div></section>');
      [0,5,6].forEach(index=>records.find('.hr-simple-task-grid').append(taskCard(links[index])));
      panel.append(records);
      const setup=$('<section class="bp-people-section"><header><h3>New joiner setup</h3><p>After creating an employee, complete these assignments in order.</p></header><div class="hr-simple-task-grid bp-people-steps"></div></section>');
      const setupLinks=[...links.slice(1,5),['Connect attendance device','Link an employee to their biometric device ID','employee-biometric-mapping-hro']];
      setupLinks.forEach((link,index)=>{const card=$(taskCard(link));card.find('.hr-task-icon').html(`<span class="bp-step-number">${index+1}</span>`);setup.find('.hr-simple-task-grid').append(card);});
      panel.append(setup);
      const organization=$('<details class="bp-people-organization"><summary>Organization setup <span>Departments, job titles, locations and work schedules</span></summary><nav aria-label="Organization setup"></nav></details>');
      [['Departments','department'],['Job titles','designation'],['Work locations','work-location-hro'],['Employment types','employment-type-hro'],['Employee HRO grades','employee-grade-hro'],['Work schedules','work-schedule-hro'],['Shift timings','shift-type-hro'],['Attendance HRO devices','attendance-device-hro']].forEach(([label,route])=>organization.find('nav').append($('<a></a>').attr('href','/app/'+sr_hrms.hro_route(route)).text(label)));
      panel.append(organization);
    } else {
      panel.empty().addClass('bp-people-workspace');
      const header = $('<header class="bp-people-header"><div></div></header>');
      header.children('div').append($('<span class="bp-people-eyebrow"></span>').text(__((frappe.boot.hro_company || 'SR HRMS') + ' / ' + workspaceKeys[key].toUpperCase())), $('<h2></h2>').text(__(title)), $('<p></p>').text(__(subtitle)));
      panel.append(header);
      renderTaskSections(panel, workspaceSections[workspaceKeys[key]], links);
    }
    if (key === 'hr-home-hro') {
      const more = $('<details class="hr-home-more"><summary>More tools</summary><nav aria-label="More HR HRO tools"></nav></details>');
      const extraLinks = [
        ['Punch records', 'employee-checkin-hro'], ['Daily attendance records', 'attendance'],
        ['Leave allocations', 'leave-allocation-hro'], ['Salary slips', 'salary-slip-hro'],
        ['Employee HRO exits', 'employee-exit-hro'],
      ];
      for (const [label, destination] of extraLinks) {
        more.find('nav').append($('<a></a>').attr('href', '/app/' + sr_hrms.hro_route(destination)).text(__(label)));
      }
      panel.append(more);
    }
    styleHomeDashboard(panel);
    main.prepend(panel);
    $(document).trigger('buopso-home-ready');
  }
  let timer;
  function styleHomeDashboard(panel) {
    if (!panel.hasClass('hr-home-dashboard')) return;
    panel.addClass('bp-people-workspace');
    panel.find('.hr-dashboard-header').addClass('bp-people-header');
    panel.find('.hr-eyebrow').addClass('bp-people-eyebrow');
    panel.find('.hr-dashboard-section').addClass('bp-people-section');
  }
  function renderEmployeeHome() {
    const route = frappe.get_route() || [];
    const home = route[0] === 'Workspaces' && String(route[1]).toLowerCase().replace(/ /g,'-') === 'hr-home-hro';
    document.body.classList.toggle('hr-simple-home', home);
    document.body.classList.add('hr-simple-employee');
    $('.page-container:visible .title-text').filter((_,el)=>['HR Home HRO','My HR HRO'].includes($(el).text().trim())).text('My Dashboard');
    $('#navbar-breadcrumbs a').filter((_,el)=>['HR Home HRO','My HR HRO'].includes($(el).text().trim())).text('My Dashboard');
    const main = $('.page-container:visible .layout-main-section').first();
    if (!home || !main.length || main.children('.hr-employee-dashboard').length) return;
    const panel = $(`<section class="hr-simple-tasks hr-home-dashboard hr-employee-dashboard" aria-label="Employee HRO self service"><header class="hr-dashboard-header"><div><div class="hr-eyebrow">${frappe.utils.escape_html(frappe.boot.hro_company || "SR HRMS")} / EMPLOYEE SELF SERVICE</div><h2>My Dashboard</h2><p>Your attendance, leave and salary records in one place.</p></div><a class="hr-primary-action" href="/app/absence-hro">Request Absence</a></header></section>`);
    const balances=$('<section class="bp-leave-summary" aria-label="My leave balances">Loading leave balances...</section>').appendTo(panel);
    frappe.call('sr_hrms.api.absence.my_leave_summary').then(({message:d})=>{
      if(!balances[0].isConnected)return;
      const cards=d.leaves.map(l=>`<a class="bp-balance-card" href="/app/absence-hro"><span>${escape(l.label)}</span><strong>${escape(String(l.balance))}<small> days available</small></strong></a>`);
      if(d.comp_off)cards.push(`<a class="bp-balance-card" href="/app/absence-hro"><span>Comp-off</span><strong>${escape(String(d.comp_off.balance))}<small> days available</small></strong><p>${escape(String(d.comp_off.earned))} days earned in total${d.comp_off.next_expiry?'<br>Next expiry: '+escape(frappe.datetime.str_to_user(d.comp_off.next_expiry)):''}</p></a>`);
      balances.html(cards.join('')||'<p>No active leave allocation. Contact HR HRO.</p>');
    }).catch(()=>balances.text('Could not load leave balances. Refresh to retry.'));
    const scheduleBox = $('<section class="bp-schedule-box"><div class="bp-schedule-heading"><div><h3>My work schedule</h3><p>Working days and shift timings | This week</p></div></div><div class="bp-schedule-days">Loading your schedule?</div></section>').appendTo(panel);
    frappe.call('sr_hrms.api.absence.my_schedule').then(({message:data})=>{
      if (!scheduleBox[0].isConnected) return;
      const time = value => value ? value.split(':').slice(0,2).join(':').padStart(5,'0') : '';
      scheduleBox.find('.bp-schedule-days').html(data.days.length ? data.days.map(d=>`<div class="bp-schedule-day ${d.working===false?'is-off':''}"><strong>${escape(d.day)}${d.attendance_status==='Present'?'<span class="bp-present-tick" aria-label="Present" title="Present">&#10003;</span>':''}</strong><small>${escape(frappe.datetime.str_to_user(d.date))}</small><span>${d.working===null?'Not assigned':d.working===false?'Weekly off':d.start && d.end?escape(time(d.start)+' to '+time(d.end)):'Timing not assigned'}</span>${d.attendance_status?`<small class="bp-day-status">${escape(d.attendance_status)}</small>`:''}</div>`).join('') : escape(data.message));
    }).catch(()=>scheduleBox.find('.bp-schedule-days').text('Could not load your schedule. Refresh to retry.'));
    const groups = [
      ['Attendance HRO & working hours',[
        ['Absence','Request WFH, Party, DH, NH or leave','absence-hro'],
        ['My attendance','Check your daily attendance status','attendance'],
        ['Correct attendance','Send missing or incorrect punch times to HR HRO','attendance-correction-hro'],

      ]],
      ['Leave & holidays',[

        ['Holiday HRO calendar','View company holidays','holiday-calendar-hro'],
      ]],
      ['My details & salary',[
        ['My profile','View your employee information','employee'],
        ['Update my details','Request changes to your personal information','employee-profile-change-request-hro'],
        ['My payslips','View your salary slips','salary-slip-hro'],
      ]],
    ];
    for (const [title,links] of groups) {
      const section = $(`<section class="hr-dashboard-section"><div class="hr-section-heading"><h3>${escape(__(title))}</h3></div><div class="hr-simple-task-grid"></div></section>`);
      links.forEach(link=>section.find('.hr-simple-task-grid').append(taskCard(link)));
      panel.append(section);
    }
    const mobileLayout = window.matchMedia('(max-width: 600px)');
    function updateEmployeeLayout() {
      if (mobileLayout.matches) {
        if (panel.children('.hr-mobile-quick').length) return;
        const quick = $('<div class="hr-mobile-quick hr-simple-task-grid"></div>');
        [['My attendance',"View today's attendance",'attendance'],['Absence','Request time off or WFH','absence-hro']].forEach(link=>quick.append(taskCard(link)));
        panel.find('.hr-dashboard-header').after(quick);
        panel.children('.hr-dashboard-section').each(function(){
          const section=$(this),title=section.find('h3').text();
          const details=$('<details class="hr-mobile-section"><summary></summary></details>');
          details.find('summary').text(title);
          section.children('.hr-section-heading').hide();
          section.before(details);details.append(section);
        });
      } else {
        panel.children('.hr-mobile-quick').remove();
        panel.children('.hr-mobile-section').each(function(){
          const details=$(this),section=details.children('.hr-dashboard-section');
          section.children('.hr-section-heading').show();
          details.before(section);details.remove();
        });
      }
    }
    // Keep one breakpoint listener even after navigating away and back.
    renderEmployeeHome.resizeCleanup?.();
    mobileLayout.addEventListener('change', updateEmployeeLayout);
    renderEmployeeHome.resizeCleanup = () => mobileLayout.removeEventListener('change', updateEmployeeLayout);
    updateEmployeeLayout();
    styleHomeDashboard(panel);
    main.prepend(panel);
  }
  function installBreadcrumbs() {
    if (!frappe.breadcrumbs || frappe.breadcrumbs.__buopso_navigation) return;
    const original = frappe.breadcrumbs.set_workspace_breadcrumb;
    frappe.breadcrumbs.set_workspace_breadcrumb = function (crumb) {
      const guide = guides[crumb.doctype];
      if (!frappe.boot?.hro_company || !(guide || crumb.module === 'SR HRMS')) {
        return original.call(this, crumb);
      }
      const group = manager() && guide ? guide[2] : 'home';
      const destination = Object.keys(workspaceKeys).find(key => workspaceKeys[key] === group) || 'hr-home-hro';
      const labels = {home:frappe.boot?.hro_user_type==='Employee HRO'?'My Dashboard':'HR Home HRO',people:'Employees',attendance:'Attendance HRO',leave:'Leave & Holidays',payroll:'Salary & Payroll',setup:'Company HRO Setup',reports:'Reports'};
      this.append_breadcrumb_element('/app/' + sr_hrms.hro_route(destination), __(labels[group] || 'HR Home HRO'));
    };
    frappe.breadcrumbs.__buopso_navigation = true;
    if (frappe.get_route()?.length) frappe.breadcrumbs.update();
  }
  $(document).on('page-change', () => {
    document.body.classList.remove('hr-simple-home');
    $('.hr-simple-tasks, .hr-simple-list-help').remove();
    clearTimeout(timer);
    timer = setTimeout(renderWorkspace, 200);
  });
  // Workspaces finish loading asynchronously; retry only when the page DOM changes.
  $(() => {
    new MutationObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(renderWorkspace, 100);
    }).observe(document.body, { childList: true, subtree: true });
    renderWorkspace();
  });
})();
