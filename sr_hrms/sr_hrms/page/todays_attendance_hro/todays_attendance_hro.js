frappe.pages["todays-attendance-hro"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __("Daily Attendance HRO"), single_column: true});
    const body = $('<div class="attendance-overview"></div>').appendTo(page.main);
    const escape = value => frappe.utils.escape_html(String(value ?? ""));
    const groups = [
        {key: "all", label: "All employees", hint: "Everyone in this company", tone: "blue"},
        {key: "present", label: "Present", hint: "Checked in or marked present", tone: "green"},
        {key: "pending", label: "Not checked in", hint: "No check-in recorded yet", tone: "amber"},
        {key: "leave", label: "On leave", hint: "Approved leave on this date", tone: "purple"},
        {key: "absent", label: "Absent", hint: "Marked absent in attendance", tone: "red"},
        {key: "half", label: "Half day", hint: "Marked half day in attendance", tone: "amber"},
        {key: "other", label: "Other statuses", hint: "Days off, remote work and more", tone: "slate"}
    ];
    let rows = [], selected = "all", selected_company = "", query = "", request_id = 0;
    let scope = null;
    let selected_date = frappe.datetime.get_today();
    let date_field;
    date_field = page.add_field({
        label: __("Attendance HRO Date"), fieldtype: "Date", fieldname: "attendance_date",
        default: selected_date,
        change() {
            if (!date_field) return; const value = date_field.get_value();
            if (value && value !== selected_date) { selected_date = value; load(); }
        }
    });
    const initialGroup = new URLSearchParams(location.search).get('group');
    if (groups.some(g=>g.key===initialGroup)) selected=initialGroup;
    function group_for(row) {
        if (["Present", "Checked In"].includes(row.status)) return "present";
        if (row.status === "Not Yet Checked In" || (row.status === "Needs Review" && !row.first_checkin)) return "pending";
        if (row.status === "On Leave") return "leave";
        if (row.status === "Absent") return "absent";
        if (row.status === "Half Day") return "half";
        return "other";
    }
    function status_label(row) {
        if (group_for(row) === "pending") return __("Not checked in");
        return __({"Checked In": "Checked in", "On Leave": "On leave", "Schedule Missing": "Schedule not set",
            "Needs Review": "Needs HR HRO review", "Weekly Off": "Weekly day off", "Work From Home": "Working from home",
            "Half Day": "Half day", "On Duty": "On duty", "Field Work": "Field work"}[row.status] || row.status);
    }
    function status_note(row) {
        if (["Weekly Off", "Holiday HRO"].includes(row.day_type) && ["Present", "Checked In"].includes(row.status))
            return row.day_type === "Weekly Off" ? __("Working on weekly off") : __("Working on holiday");
        if (row.status === "Checked In") return __("Final attendance pending");
        if (row.status === "Needs Review") return __("Attendance HRO needs HR HRO review");
        if (row.status === "Schedule Missing") return __("Ask HR HRO to assign a work schedule");
        return "";
    }
    function format_time(value) {
        if (!value) return __("Not recorded");
        // Timestamps already use the site's local timezone.
        const match = String(value).match(/\b(\d{2}):(\d{2})/);
        if (!match) return value;
        const hour = Number(match[1]);
        return `${hour % 12 || 12}:${match[2]} ${hour < 12 ? "AM" : "PM"}`;
    }
    function render_results() {
        const company_rows = rows.filter(row => !selected_company || row.company === selected_company);
        const counts = {all: company_rows.length};
        company_rows.forEach(row => { const key = group_for(row); counts[key] = (counts[key] || 0) + 1; });
        body.find(".attendance-cards").html(groups.map(group => `<button type="button" class="attendance-card tone-${group.tone}${selected === group.key ? ' is-selected' : ''}" data-group="${group.key}" aria-pressed="${selected === group.key}">
            <span class="attendance-card-label">${escape(__(group.label))}</span><strong>${counts[group.key] || 0}</strong>
            <span class="attendance-card-hint">${escape(__(group.key === "all" && !selected_company && !scope ? "Across all companies" : group.hint))}</span>
        </button>`).join(""));
        body.find("[data-group]").on("click", function () { selected = $(this).attr("data-group"); render_results(); });
        const search = query.trim().toLowerCase();
        const visible = company_rows.filter(row => (selected === "all" || group_for(row) === selected) &&
            [row.employee_name, row.employee_code, row.company, row.department].some(value => (value || "").toLowerCase().includes(search)));
        body.find(".attendance-results-title").text(__(groups.find(group => group.key === selected).label));
        body.find(".attendance-result-count").text(__("{0} of {1} employees", [visible.length, company_rows.length]));
        body.find(".attendance-clear").prop("hidden", selected === "all" && !query && !selected_company);
        body.find(".attendance-results").html(visible.length ? `<div class="attendance-table-scroll"><table class="attendance-table"><thead><tr>
            <th scope="col">${__("Employee HRO")}</th>${frappe.boot.hro_company ? '' : `<th scope="col">${__("Company HRO")}</th>`}<th scope="col">${__("Attendance HRO status")}</th><th scope="col">${__("Shift")}</th><th scope="col">${__("In time")}</th><th scope="col">${__("Out time")}</th><th scope="col">${__("Worked hours")}</th><th scope="col"><span class="sr-only">${__("Actions")}</span></th>
            </tr></thead><tbody>${visible.map(row => {
                const group = groups.find(item => item.key === group_for(row));
                const initials = (row.employee_name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join("");
                const note = status_note(row);
                return `<tr><td><div class="attendance-person"><span class="attendance-avatar" aria-hidden="true">${escape(initials)}</span><div><a class="attendance-name" href="/app/employee-hro/${encodeURIComponent(row.employee)}">${escape(row.employee_name)}</a><span class="attendance-department">${escape(row.department || __("Department HRO not assigned"))}</span></div></div></td>
                    ${frappe.boot.hro_company ? '' : `<td>${escape(row.company)}</td>`}<td><span class="attendance-badge tone-${group.tone}">${escape(status_label(row))}</span>${note ? `<small class="attendance-status-note">${escape(note)}</small>` : ''}</td>
                    <td>${escape(row.shift || 'Not assigned')}</td><td class="attendance-time">${escape(format_time(row.first_checkin))}${row.time_source !== "Recorded punches" ? `<small class="attendance-status-note">${escape(row.time_source)}</small>` : ""}</td><td class="attendance-time">${escape(format_time(row.last_checkout))}</td><td>${row.working_hours == null ? 'Pending' : escape(Number(row.working_hours).toFixed(2))+' h'}</td><td>${row.attendance ? `<a class="attendance-details" href="/app/attendance-hro/${encodeURIComponent(row.attendance)}" aria-label="${escape(__("View attendance for {0}", [row.employee_name]))}">${__("View details")} <span aria-hidden="true">&#8594;</span></a>` : ''}</td></tr>`;
            }).join("")}</tbody></table></div>` : `<div class="attendance-empty"><strong>${__("No employees to show")}</strong><p>${query || selected_company || selected !== "all" ? __("Try another status, company, or employee name.") : __("Employees will appear here once they are added to your company.")}</p></div>`);
    }
    function render(data) {
        scope = data.company;
        const companies = [...new Set(rows.map(row => row.company))].sort();
        if (selected_company && !companies.includes(selected_company)) selected_company = "";
        body.html(`<section class="attendance-intro"><div><p class="attendance-eyebrow">${escape(frappe.datetime.str_to_user(data.date))}</p><h2>${__("Daily attendance")}</h2><p>${__("Select a date, search a name, or choose a status.")}</p></div><div class="attendance-updated">${__("Updated at {0}", [format_time(frappe.datetime.now_datetime())])}<br><span>${__("Use Refresh to see new check-ins")}</span></div></section>
            <div class="attendance-filters">${scope ? `<div class="attendance-company-scope"><span>${__("Company HRO")}</span><strong>${escape(scope)}</strong></div>` : `<label>${__("Company HRO")}<select class="form-control attendance-company"><option value="">${__("All companies")}</option>${companies.map(company => `<option value="${escape(company)}"${company === selected_company ? ' selected' : ''}>${escape(company)}</option>`).join("")}</select></label>`}
            <label class="attendance-search-label">${__("Find an employee")}<input type="search" class="form-control attendance-search" placeholder="${__("Type a name or department")}" value="${escape(query)}"></label></div>
            <div class="attendance-cards" role="group" aria-label="${__("Filter employees by attendance")}"></div>
            <p class="attendance-note">${__("Not checked in does not mean absent. Present includes employees who have checked in and those marked present.")}</p>
            <section class="attendance-list"><header><div><h3 class="attendance-results-title"></h3><span class="attendance-result-count" role="status" aria-live="polite"></span></div><button type="button" class="btn btn-default attendance-clear">${__("Clear filters")}</button></header><div class="attendance-results"></div></section>
            <details class="attendance-help"><summary>${__("How to read these statuses")}</summary><p>${__("Checked in means a check-in was recorded for this attendance date. The final attendance result may be confirmed later. Absent means an attendance record marks the employee absent. For overnight shifts, check-ins may belong to the previous day.")}</p></details>`);
        body.find(".attendance-company").on("change", function () { selected_company = this.value; render_results(); });
        body.find(".attendance-search").on("input", function () { query = this.value; render_results(); });
        body.find(".attendance-clear").on("click", () => {
            selected = "all"; selected_company = ""; query = "";
            body.find(".attendance-company").val(""); body.find(".attendance-search").val(""); render_results();
        });
        render_results();
    }
    async function load() {
        const id = ++request_id;
        page.set_title(selected_date === frappe.datetime.get_today() ? __("Today's Attendance HRO") : __("Attendance HRO — {0}", [frappe.datetime.str_to_user(selected_date)]));
        body.html(`<div class="attendance-empty" role="status">${__("Loading attendance...")}</div>`);
        try {
            const result = await frappe.call({method: "sr_hrms.api.daily_overview.get_attendance", args: {date: selected_date}});
            if (id !== request_id) return;
            rows = result.message.employees;
            render(result.message);
        } catch (error) {
            if (id === request_id) { rows = []; body.html(`<div class="attendance-empty" role="alert"><strong>${__("Attendance HRO could not be loaded")}</strong><p>${__("Click Refresh to try again. If this continues, ask your administrator to check your company access.")}</p></div>`); }
        }
    }
    page.set_primary_action(__("Refresh"), load, "refresh");
    page.add_inner_button(__("Employee HRO attendance & leave"), () => frappe.set_route("employee-attendance-summary-hro"));
    page.add_inner_button(__("Today"), () => date_field.set_value(frappe.datetime.get_today()));
    page.add_inner_button(__("Holiday HRO Calendar"), () => frappe.set_route("holiday-calendar-hro"));
    wrapper.refresh_attendance = load;
    wrapper.apply_attendance_group = function () {
        const group = sessionStorage.getItem('bpAttendanceGroup') || new URLSearchParams(location.search).get('group') || frappe.route_options?.group;
        if (groups.some(g=>g.key===group)) selected=group;
        sessionStorage.removeItem('bpAttendanceGroup');
    };
};
frappe.pages["todays-attendance-hro"].on_page_show = function (wrapper) {
    frappe.breadcrumbs.add({type: 'Custom', route: '/app/attendance-operations-hro', label: __('Attendance HRO')});
    wrapper.apply_attendance_group();
    wrapper.refresh_attendance();
};
