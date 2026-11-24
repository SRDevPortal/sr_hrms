frappe.pages["holiday-calendar-hro"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __("Holiday Calendar"), single_column: true});
    const body = $('<div class="p-4"></div>').appendTo(page.main);
    const escape = value => frappe.utils.escape_html(String(value || ""));
    let request_id = 0, ready = false;
    const month = page.add_field({fieldname: "month", label: __("Month"), fieldtype: "Date", default: frappe.datetime.get_today(), change: () => load()});
    let company;
    if (frappe.session.user === "Administrator" || frappe.user_roles.some(role => ["HR HRO", "Admin HRO", "HR Manager HRO", "HR User HRO"].includes(role))) {
        if (!frappe.boot.hro_company) company = page.add_field({fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", change: () => load()});
        page.add_inner_button(__("Holiday lists"), () => frappe.set_route("List", "Holiday List"));
    }
    async function load() {
        if (!ready) return;
        const id = ++request_id;
        body.text(__("Loading holidays…"));
        try {
            const result = await frappe.call({method: "sr_hrms.api.daily_overview.get_holidays", args: {month: month.get_value(), company: company && company.get_value()}});
            if (id !== request_id) return;
            const data = result.message;
            const [year, month_number] = data.month.split("-").map(Number);
            const start = new Date(year, month_number - 1, 1);
            const days = new Date(year, month_number, 0).getDate();
            const by_day = {};
            data.holidays.forEach(holiday => {
                const day = Number(holiday.holiday_date.slice(8, 10));
                (by_day[day] ||= []).push(holiday);
            });
            const cells = Array.from({length: start.getDay()}, () => '<td></td>');
            for (let day = 1; day <= days; day++) {
                const events = by_day[day] || [];
                cells.push(`<td style="overflow-wrap:anywhere;height:95px;vertical-align:top;${events.length ? 'background:var(--control-bg);' : ''}"><strong>${day}</strong>${events.map(event => `<div class="mt-2"><strong>${escape(event.description)}</strong><br><small>${escape(__(event.holiday_type))} · ${escape(event.holiday_list)}${data.company ? '' : ' · ' + escape(event.company)}</small></div>`).join("")}</td>`);
            }
            while (cells.length % 7) cells.push('<td></td>');
            let weeks = "";
            for (let i = 0; i < cells.length; i += 7) weeks += `<tr>${cells.slice(i, i + 7).join("")}</tr>`;
            body.html(`<h3>${escape(start.toLocaleDateString(undefined, {month: "long", year: "numeric"}))}</h3><p>${escape((data.company===frappe.boot.hro_company ? frappe.boot.hro_company_name : data.company) || __("All companies"))}</p><p class="text-muted">${__("Company holiday lists are shown below. Your applicable holidays depend on your assigned work schedule; weekly offs are configured separately.")}</p>
                ${data.holidays.length ? '' : `<p>${__("No holidays configured for this month.")}</p>`}
                <div class="table-responsive"><table class="table table-bordered" style="table-layout:fixed;width:100%;min-width:875px"><thead><tr>${["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"].map(day => `<th scope="col">${__(day)}</th>`).join("")}</tr></thead><tbody>${weeks}</tbody></table></div>`);
        } catch (error) {
            if (id === request_id) body.text(__("Unable to load holidays. Check your company access and try Refresh."));
        }
    }
    page.set_primary_action(__("Refresh"), load, "refresh");
    page.add_inner_button(__("Previous month"), () => month.set_value(frappe.datetime.add_months((month.get_value() || frappe.datetime.get_today()).slice(0, 7) + "-01", -1)));
    page.add_inner_button(__("Next month"), () => month.set_value(frappe.datetime.add_months((month.get_value() || frappe.datetime.get_today()).slice(0, 7) + "-01", 1)));
    wrapper.refresh_holidays = load;
    ready = true;
};
frappe.pages["holiday-calendar-hro"].on_page_show = function (wrapper) { wrapper.refresh_holidays(); };
