frappe.pages['hr-policy-setup'].on_page_load = function(wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __('HR Policy Setup'), single_column: true});
    if (!document.getElementById('hr-policy-setup-css')) {
        $('<link>', {id: 'hr-policy-setup-css', rel: 'stylesheet', href: '/assets/sr_hrms/css/policy_setup.css?v=1'}).appendTo(document.head);
    }
    const root = $('<div class="hp-setup"></div>').appendTo(page.main);
    const esc = value => frappe.utils.escape_html(String(value ?? ''));
    const text = value => esc(__(value));
    const url = type => '/app/' + frappe.router.slug(type);
    const link = (label, type, cls = '') => `<a class="${cls}" href="${url(type)}">${text(label)}</a>`;
    let sequence = 0;
    const groups = [
        ['Company policy rules', 'Probation leave, early departure, overtime eligibility, approvers and unused leave treatment.', [['Open policy settings', 'HR Policy Settings']]],
        ['Attendance & shifts', 'Set punch-based attendance thresholds, shift timings and regular working days.', [['Attendance rules', 'Attendance Policy'], ['Shifts', 'Shift Type'], ['Work schedules', 'Work Schedule']]],
        ['Leave entitlements', 'Manage leave types, yearly allowances and monthly credits for your employees.', [['Leave policies', 'Leave Policy'], ['Leave types', 'Leave Type']]],
        ['Holidays & weekly offs', 'Maintain your holiday calendar. Configure comp-off, holiday pay and off-day rules in policy settings.', [['Holiday lists', 'Holiday List'], ['Benefit rules', 'HR Policy Settings']]],
        ['Overtime pay', 'Connect eligible overtime hours to an earning rule, hourly rate and salary structure.', [['Payroll rules', 'Payroll Rule'], ['Salary structures', 'Salary Structure']]],
        ['Employee assignments', 'Apply the right policy, leave entitlement and schedule to each employee for specific dates.', [['Policy assignments', 'HR Policy Assignment'], ['Leave assignments', 'Leave Policy Assignment'], ['Schedule assignments', 'Work Schedule Assignment'], ['Shift assignments', 'Shift Assignment']]],
    ];
    function render(data) {
        if (!data.company) {
            root.html(`<section class="hp-empty"><span class="hp-eyebrow">${text('GETTING STARTED')}</span><h2>${text('Set up your company first')}</h2><p>${text('Your policies, holidays and employee assignments will be organised under your company.')}</p>${link('Open company setup', 'Company', 'btn btn-primary')}</section>`);
            return;
        }
        root.html(`
            <header class="hp-hero"><div><span class="hp-eyebrow">${text('PEOPLE OPERATIONS')}</span><h1>${text('Your policies. One place.')}</h1><p>${text('Configure company rules, assign them to employees and review requests.')}</p><span class="hp-company">${esc(data.company)}</span></div><div class="hp-actions">${link('Manage policies', 'HR Policy Settings', 'btn btn-primary')}${link('View assignments', 'HR Policy Assignment', 'btn btn-default')}</div></header>
            <div class="hp-notice"><span class="hp-notice-mark" aria-hidden="true">✓</span><div><strong>${text('Existing rules stay in place')}</strong><span>${text('New settings take effect only after you activate a policy and, where required, assign it to employees.')}</span></div></div>
            <ol class="hp-steps" aria-label="${text('Configuration sequence')}">${[
                ['Configure', 'Review rules and save a policy version.'],
                ['Activate & assign', 'Choose effective dates and employees.'],
                ['Preview & verify', 'Check the applicable policy for an employee.'],
            ].map(([title, description], i) => `<li><span>${i + 1}</span><div><strong>${text(title)}</strong><p>${text(description)}</p></div></li>`).join('')}</ol>
            <section aria-labelledby="hp-library-title"><div class="hp-section-heading"><div><h2 id="hp-library-title">${text('Configuration library')}</h2><p>${text('Choose the area you want to configure.')}</p></div><span class="hp-caption">${text('HR & admin settings')}</span></div><div class="hp-grid">${groups.map(([title, description, links], i) => `<article class="hp-card"><span class="hp-card-number">0${i + 1}</span><h3>${text(title)}</h3><p>${text(description)}</p><div class="hp-card-links">${links.map(([label, type]) => link(label, type)).join('')}</div></article>`).join('')}</div></section>
            <section class="hp-requests" aria-labelledby="hp-requests-title"><div class="hp-section-heading"><div><h2 id="hp-requests-title">${text('Requests & roster changes')}</h2><p>${text('Day-to-day actions after your rules are configured.')}</p></div></div><div class="hp-request-grid">${[
                ['Short leave', 'Review monthly allowances and fractional paid/unpaid leave.', 'Short Leave Request'],
                ['Early departure', 'Review requests against monthly allowances.', 'Early Departure Request'],
                ['Attendance permissions', 'Monthly late/early allowances independent of Short Leave.', 'Attendance Permission Request'],
                ['Overtime approvals', 'Review recorded overtime before payroll closing.', 'Overtime Approval'],
                ['Roster exceptions', 'Plan a working day or weekly off for a future date.', 'Work Schedule Exception'],
            ].map(([title, description, type]) => `<a class="hp-request" href="${url(type)}"><div><h3>${text(title)}</h3><p>${text(description)}</p></div><span aria-hidden="true">↗</span></a>`).join('')}</div></section>
            <details class="hp-templates"><summary><div><strong>${text('Optional starter templates')}</strong><span>${text('Editable examples to help with initial setup. They do not activate automatically.')}</span></div><span class="hp-template-label">${text(data.complete ? 'Available' : 'Set up')}</span></summary><div class="hp-template-content">${data.templates.length ? `<div class="hp-template-list">${data.templates.map(row => `<a href="${url(row.doctype)}/${encodeURIComponent(row.name)}"><div><strong>${esc(row.description)}</strong><small>${esc(row.name)}</small></div>${row.status ? `<span class="hp-status">${esc(row.status)}</span>` : '<span aria-hidden="true">↗</span>'}</a>`).join('')}</div>` : `<p>${text('No starter templates have been prepared. You can use your existing policies above, or create editable examples here.')}</p>`}${!data.complete ? `<button class="btn btn-default" data-action="prepare">${text('Prepare missing starter templates')}</button>` : ''}</div></details>
            <footer class="hp-footer"><strong>${text('Changing a published policy?')}</strong> ${text('Duplicate it and activate a new dated version. Use “Preview employee policy” on an assignment to check which rules apply.')}</footer>
        `);
    }
    async function load() {
        const token = ++sequence;
        root.attr('aria-busy', 'true').html(`<div class="hp-loading" role="status">${text('Loading policy setup…')}</div>`);
        try {
            const {message: data} = await frappe.call('sr_hrms.setup.starter_policies.overview');
            if (token !== sequence) return;
            render({...data, templates: data.templates || []});
        } catch (error) {
            if (token !== sequence) return;
            root.html(`<div class="hp-empty" role="alert"><h2>${text('Could not load policy setup')}</h2><p>${text('Check your connection and try again.')}</p><button class="btn btn-primary" data-action="retry">${text('Try again')}</button></div>`);
        } finally {
            if (token === sequence) root.attr('aria-busy', 'false');
        }
    }
    root.on('click', '[data-action="retry"]', load);
    root.on('click', '[data-action="prepare"]', async function() {
        const button = $(this);
        button.prop('disabled', true).text(__('Preparing templates…'));
        try {
            await frappe.call({method: 'sr_hrms.setup.starter_policies.prepare', freeze: true});
            await load();
        } finally {
            button.prop('disabled', false).text(__('Prepare missing starter templates'));
        }
    });
    wrapper.load_policy_setup = load;
};
frappe.pages['hr-policy-setup'].on_page_show = wrapper => wrapper.load_policy_setup();
