// Preserve existing bookmarks after the supporting DocTypes are renamed.
(() => {
    const routes = {
"monthly-leave-closing-hro":"monthly-leave-closing",
"mark-attendance-hro":"mark-attendance",
"Attendance HRO":"Attendance",
"attendance-hro":"attendance",
"Attendance Request HRO":"Attendance Request",
"attendance-request-hro":"attendance-request",
"Employee Exit HRO":"Employee Separation",
"employee-exit-hro":"employee-separation",
"Leave Allocation HRO":"Leave Allocation",
"leave-allocation-hro":"leave-allocation",
"Leave Application HRO":"Leave Application",
"leave-application-hro":"leave-application",
"Leave Ledger Entry HRO":"Leave Ledger Entry",
"leave-ledger-entry-hro":"leave-ledger-entry",
"Leave Policy Assignment HRO":"Leave Policy Assignment",
"leave-policy-assignment-hro":"leave-policy-assignment",
"Payroll Entry HRO":"Payroll Entry",
"payroll-entry-hro":"payroll-entry",
"Payroll Variable Input HRO":"Additional Salary",
"payroll-variable-input-hro":"additional-salary",
"Salary Structure Assignment HRO":"Salary Structure Assignment",
"salary-structure-assignment-hro":"salary-structure-assignment",
"Salary Structure HRO":"Salary Structure",
"salary-structure-hro":"salary-structure",
"Salary Slip HRO":"Salary Slip",
"salary-slip-hro":"salary-slip",
"Attendance Regularization HRO":"Attendance Regularization",
"attendance-regularization-hro":"attendance-regularization",
"Comp Off Request HRO":"Holiday Work Request",
"comp-off-request-hro":"holiday-work-request",
"Payroll Tax Declaration HRO":"Payroll Tax Declaration",
"payroll-tax-declaration-hro":"payroll-tax-declaration",
        "Leave Policy HRO": "Leave Policy",
        "leave-policy-hro": "leave-policy",
        "Employee Company Transfer HRO": "Employee Transfer",
        "employee-company-transfer-hro": "employee-transfer",
        'Work Schedule HRO': 'Work Schedule',
        'work-schedule-hro': 'work-schedule',
        'Work Schedule Assignment HRO': 'Work Schedule Assignment',
        'work-schedule-assignment-hro': 'work-schedule-assignment',
        'Payroll Period HRO': 'Payroll Cycle',
        'payroll-period-hro': 'payroll-cycle',

        "Shift Assignment HRO": "Shift Assignment",
        "shift-assignment-hro": "shift-assignment",
        "Leave Type HRO": "Leave Type",
        "leave-type-hro": "leave-type",
        "Salary Component HRO": "Salary Component",
        "salary-component-hro": "salary-component",
        'Comp Off Ledger Entry HRO': 'Comp Off Ledger Entry',
        'comp-off-ledger-entry-hro': 'comp-off-ledger-entry',
        'Exit Clearance Task HRO': 'Exit Clearance Task',
        'exit-clearance-task-hro': 'exit-clearance-task',
        'Exit Settlement Item HRO': 'Exit Settlement Item',
        'exit-settlement-item-hro': 'exit-settlement-item',
        'HR Message HRO': 'HR Message',
        'hr-message-hro': 'hr-message',
        'Leave Accrual HRO': 'Leave Accrual',
        'leave-accrual-hro': 'leave-accrual',
        'Leave Balance Adjustment HRO': 'Leave Balance Adjustment',
        'leave-balance-adjustment-hro': 'leave-balance-adjustment',
        'People Event HRO': 'People Event',
        'people-event-hro': 'people-event',
        'Work Schedule Day HRO': 'Work Schedule Day',
        'work-schedule-day-hro': 'work-schedule-day',

        'employee-checkin-hro': 'employee-checkin',
        'Employee Checkin HRO': 'Employee Checkin',
        'employee-hro': 'employee',
        'Employee HRO': 'Employee',
        'holiday-list-hro': 'holiday-list',
        'Holiday List HRO': 'Holiday List',
        'leave-period-hro': 'leave-period',
        'Leave Period HRO': 'Leave Period',
        'work-location-hro': 'branch',
        'Work Location HRO': 'Branch',
        'shift-type-hro': 'shift-type',
        'Shift Type HRO': 'Shift Type',
        'Employee Address HRO': 'SR Employee Address',
        'Employee Dependent HRO': 'SR Employee Dependent',
        'Employee Document HRO': 'SR Employee Document',
        'Employee Emergency Contact HRO': 'SR Employee Emergency Contact',
        'absence-category-hro': 'absence-category',
        'Absence Category HRO': 'Absence Category',
        'absence-settings-hro': 'absence-settings',
        'Absence Settings HRO': 'Absence Settings',
        'hr-email-settings-hro': 'hr-email-settings',
        'HR Email Settings HRO': 'HR Email Settings',
        'hr-policy-settings-hro': 'hr-policy-settings',
        'HR Policy Settings HRO': 'HR Policy Settings',
        'company-payroll-settings-hro': 'company-payroll-settings',
        'Company Payroll Settings HRO': 'Company Payroll Settings',
        'employee-payroll-profile-hro': 'employee-payroll-profile',
        'Employee Payroll Profile HRO': 'Employee Payroll Profile',
        'employee-profile-change-request-hro': 'employee-profile-change-request',
        'Employee Profile Change Request HRO': 'Employee Profile Change Request',
        'leave-monthly-settlement-hro': 'leave-monthly-settlement',
        'Leave Monthly Settlement HRO': 'Leave Monthly Settlement',
        'payroll-rule-parameter-hro': 'payroll-rule-parameter',
        'Payroll Rule Parameter HRO': 'Payroll Rule Parameter',
        'payroll-rule-slab-hro': 'payroll-rule-slab',
        'Payroll Rule Slab HRO': 'Payroll Rule Slab',
        'payroll-rule-hro': 'payroll-rule',
        'Payroll Rule HRO': 'Payroll Rule',
        'salary-assignment-override-hro': 'salary-assignment-override',
        'Salary Assignment Override HRO': 'Salary Assignment Override',
        'department-hro': 'department',
        'Department HRO': 'Department',
        'designation-hro': 'designation',
        'Designation HRO': 'Designation',
        'employment-type-hro': 'employment-type',
        'Employment Type HRO': 'Employment Type',
        'employee-grade-hro': 'employee-grade',
        'Employee Grade HRO': 'Employee Grade',
        'company-hro': 'company',
        'Company HRO': 'Company',
        'attendance-device-hro': 'attendance-device',
        'employee-biometric-mapping-hro': 'employee-biometric-mapping',
        'device-sync-log-hro': 'device-sync-log',
        'device-sync-error-hro': 'device-sync-error',
        'attendance-policy-hro': 'attendance-policy',
        'Attendance Device HRO': 'Attendance Device',
        'Employee Biometric Mapping HRO': 'Employee Biometric Mapping',
        'Device Sync Log HRO': 'Device Sync Log',
        'Device Sync Error HRO': 'Device Sync Error',
        'Attendance Policy HRO': 'Attendance Policy',
        'attendance-period-hro': 'attendance-period',
        'attendance-processing-log-hro': 'attendance-processing-log',
        'attendance-processing-error-hro': 'attendance-processing-error',
        'Attendance Period HRO': 'Attendance Period',
        'Attendance Processing Log HRO': 'Attendance Processing Log',
        'Attendance Processing Error HRO': 'Attendance Processing Error',
    };
    const employeeFields = {"employee_code":"employee_number","status":"custom_sr_status","login_email":"custom_sr_login_email","preferred_name":"custom_sr_preferred_name","full_name":"employee_name","gender":"custom_sr_gender","marital_status":"custom_sr_marital_status","blood_group":"custom_sr_blood_group","nationality":"custom_sr_nationality","mobile_no":"cell_number","alternate_mobile_no":"custom_sr_alternate_mobile_no","addresses":"custom_sr_addresses","work_location":"branch","employee_grade":"custom_sr_employee_grade","original_joining_date":"custom_sr_original_joining_date","current_company_joining_date":"date_of_joining","confirmation_date":"custom_sr_confirmation_date","probation_end_date":"custom_sr_probation_end_date","notice_period_days":"custom_sr_notice_period_days","resignation_date":"custom_sr_resignation_date","last_working_date":"custom_sr_last_working_date","retirement_date":"custom_sr_retirement_date","exit_reason":"custom_sr_exit_reason","payment_mode":"custom_sr_payment_mode","bank_account_masked":"custom_sr_bank_account_masked","account_holder_name":"custom_sr_account_holder_name","bank_branch":"custom_sr_bank_branch","bank_account_type":"custom_sr_bank_account_type","bank_account_number":"custom_sr_bank_account_number","ifsc":"custom_sr_ifsc","cancelled_cheque":"custom_sr_cancelled_cheque","pan_masked":"custom_sr_pan_masked","aadhaar_masked":"custom_sr_aadhaar_masked","uan_masked":"custom_sr_uan_masked","pf_member_id_masked":"custom_sr_pf_member_id_masked","esic_ip_number_masked":"custom_sr_esic_ip_number_masked","pan_number":"custom_sr_pan_number","aadhaar_number":"custom_sr_aadhaar_number","uan":"custom_sr_uan","pf_member_id":"custom_sr_pf_member_id","esic_ip_number":"custom_sr_esic_ip_number","emergency_contacts":"custom_sr_emergency_contacts","dependants":"custom_sr_dependants","previous_experience":"external_work_history","employee_documents":"custom_sr_employee_documents","company_history":"custom_sr_company_history","father_name":"custom_sr_father_name","manager":"custom_sr_manager"};
    const translate = route => {
        const index = ['Form', 'List'].includes(route[0]) ? 1 : 0;
        if (routes[route[index]]) {
            const target = [...route];
            target[index] = routes[route[index]];
            if (['Absence Settings HRO', 'HR Email Settings HRO'].includes(route[index])
                && target[index + 1] === route[index]) {
                target[index + 1] = target[index];
            }
            if (['Company HRO', 'company-hro'].includes(route[index]) && target[index + 1]
                && !String(target[index + 1]).startsWith('new-') && frappe.boot?.hro_company) {
                target[index + 1] = frappe.boot.hro_company;
            }
            if (['Employee HRO', 'employee-hro'].includes(route[index])) {
                const options = frappe.route_options || (typeof window !== 'undefined' && window.location
                    ? Object.fromEntries(new URLSearchParams(window.location.search)) : {});
                frappe.route_options = Object.fromEntries(Object.entries(options).map(([field, value]) =>
                    [employeeFields[field] || field, value]));
            }
            return target;
        }
        return route;
    };
    // A removed DocType never emits page-change: Frappe reports Not Found first.
    // Translate before route resolution so both clicks and bookmarked URLs work.
    if (frappe.router?.convert_to_standard_route) {
        const convert = frappe.router.convert_to_standard_route;
        frappe.router.convert_to_standard_route = function (route) {
            const target = translate(route);
            if (target !== route && typeof window !== 'undefined') {
                const url = new URL(window.location.href);
                const parts = url.pathname.split('/');
                const index = ['Form', 'List'].includes(parts[2]) ? 3 : 2;
                const old = decodeURIComponent(parts[index] || '');
                if (routes[old]) {
                    parts[index] = encodeURIComponent(routes[old]);
                    if (['company-hro', 'Company HRO'].includes(old) && parts[index + 1]
                        && !decodeURIComponent(parts[index + 1]).startsWith('new-')
                        && frappe.boot?.hro_company) parts[index + 1] = encodeURIComponent(frappe.boot.hro_company);
                    url.pathname = parts.join('/');
                    if (['employee-hro', 'Employee HRO'].includes(old)) {
                        for (const [key, value] of [...url.searchParams]) {
                            if (employeeFields[key]) {
                                url.searchParams.delete(key);
                                url.searchParams.set(employeeFields[key], value);
                            }
                        }
                    }
                    window.history.replaceState(window.history.state, '', url);
                }
            }
            return convert.call(this, target);
        };
    }
    const redirect = () => {
        const route = frappe.get_route() || [];
        const target = translate(route);
        if (target !== route) frappe.set_route(...target);
    };
    $(document).on('page-change', redirect);
    if (frappe.router) redirect();
})();
