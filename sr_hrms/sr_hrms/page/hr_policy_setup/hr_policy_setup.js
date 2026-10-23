frappe.pages['hr-policy-setup'].on_page_load = function(wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __('HR Policy Setup'), single_column: true});
    const body = $('<div class="p-4"></div>').appendTo(page.main);
    const escape = value => frappe.utils.escape_html(String(value || ''));
    async function load() {
        const {message: data} = await frappe.call('sr_hrms.setup.starter_policies.overview');
        body.empty();
        if (!data.company) {
            $('<p></p>').text(__('Create your Company first. Starter templates will be prepared when company setup completes.')).appendTo(body);
            $('<button class="btn btn-primary"></button>').text(__('Company setup')).appendTo(body).on('click',()=>frappe.set_route('List','Company'));
            return;
        }
        $('<h3></h3>').text(__('Review your starter policies')).appendTo(body);
        $('<p></p>').text(__('These editable examples are not activated or assigned to employees automatically. Review hours, leave entitlement, benefit and expiry before publishing. Existing policies and employee assignments are preserved.')).appendTo(body);
        if (!data.complete) {
            $('<button class="btn btn-primary mb-3"></button>').text(__('Prepare missing starter templates')).appendTo(body).on('click', async function() {
                $(this).prop('disabled', true);
                try { await frappe.call({method:'sr_hrms.setup.starter_policies.prepare', freeze:true}); await load(); }
                catch (error) { $(this).prop('disabled', false); }
            });
        }
        data.templates.forEach(row => {
            const section = $('<div class="border rounded p-3 mb-2"></div>').appendTo(body);
            $('<a></a>').attr('href', '/app/' + frappe.router.slug(row.doctype) + '/' + encodeURIComponent(row.name))
                .text(row.description).appendTo(section);
            if(row.status) $('<span class="ml-3"></span>').text(row.status).appendTo(section);
        });
        body.append(`<h4 class="mt-4">${escape(__('Finish setup'))}</h4><ol>
            <li>Review attendance thresholds and shift timing; choose a 5-day or 6-day schedule.</li>
            <li>Review yearly/monthly leave entitlement. Add your real holiday list to the schedule.</li>
            <li>Open the company rules above, choose the first of a future month as the effective date, review automatic comp-off (8/4 hours; 3-month expiry by default), then use Activate Policy. Holiday benefits are off in this starter example.</li>
            <li>Assign the chosen Work Schedule, Shift and Leave Policy to employees for the intended dates. Templates alone do not grant leave.</li>
            <li>Keep the scheduler and background worker running for monthly credits and closing. Eligible weekly-off benefits are generated when attendance is processed.</li>
            <li>For later changes to published leave/benefit rules, duplicate the policy and publish a new effective-dated version.</li></ol>`);
        for(const [label, type] of [['Work schedule assignments','Work Schedule Assignment'],['Shift assignments','Shift Assignment'],['Leave policy assignments','Leave Policy Assignment'],['All company policy versions','HR Policy Settings']]) {
            $('<button class="btn btn-default mr-2 mb-2"></button>').text(__(label)).appendTo(body).on('click',()=>frappe.set_route('List',type));
        }
    }
    wrapper.load_policy_setup = load;
};
frappe.pages['hr-policy-setup'].on_page_show = wrapper => wrapper.load_policy_setup();
