frappe.pages['hr-policy-setup'].on_page_load = function(wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __('Company Setup & Policies'), single_column: true});
    if (!document.getElementById('hr-policy-setup-css')) {
        $('<link>', {id: 'hr-policy-setup-css', rel: 'stylesheet', href: '/assets/sr_hrms/css/policy_setup.css?v=2'}).appendTo(document.head);
    }
    const root = $('<div class="hp-setup"></div>').appendTo(page.main);
    const esc = value => frappe.utils.escape_html(String(value ?? ''));
    const text = value => esc(__(value));
    const url = type => '/app/' + frappe.router.slug(type);
    const link = (label, type, cls = '') => !sr_hrms.can_show_task(frappe.router.slug(type)) ? '' : `<a class="${cls}" href="${url(type)}">${text(label)}</a>`;
    let sequence = 0;
    const groups = [
        ['company', 'Company & Teams', 'Maintain company identity and the organisation used in employee records.', [
            ['Company details', 'Company'], ['Departments', 'Department'], ['Job titles', 'Designation'],
            ['Work locations', 'Branch'], ['Employment types', 'Employment Type'], ['Employee grades', 'Employee Grade']]],
        ['attendance', 'Work Schedule & Attendance', 'Define working days, shifts and holidays, then the rules that classify attendance.', [
            ['Working days & weekly offs', 'Work Schedule'], ['Shift timings', 'Shift Type'],
            ['Holiday lists', 'Holiday List'], ['Attendance rules & grace', 'Attendance Policy']]],
        ['leave', 'Leave Rules', 'Set entitlement and monthly credits here. The linked HR policy controls day counting, probation and unused leave treatment.', [
            ['Leave entitlement & monthly credit', 'Leave Policy'], ['Leave types', 'Leave Type'], ['Leave periods', 'Leave Period']]],
        ['approvals', 'HR Policy & Approvals', 'Review dated policy versions for leave calculation, approval routing, attendance automation, short leave, overtime and off-day benefits.', [
            ['Policy versions & benefit rules', 'HR Policy Settings'], ['Absence request categories', 'Absence Settings']]],
        ['payroll', 'Salary & Payroll Rules', 'Keep salary structures and payroll calculations together. Employee salary amounts are assigned separately.', [
            ['Salary templates', 'Salary Structure'], ['Salary components', 'Salary Component'], ['Payroll settings', 'Company Payroll Settings'],
            ['Payroll calculation rules', 'Payroll Rule'], ['Payroll periods', 'Payroll Cycle']]],
        ['assignments', 'Assignments & Preview', 'Start with an employee to review Work & Leave Assignment. Department and group policies use dated assignments; preview the applicable policy before activation.', [
            ['Employee work, leave & salary setup', 'Employee'], ['Department / group policy assignments', 'HR Policy Assignment'],
            ['Working day assignments', 'Work Schedule Assignment'], ['Shift assignments', 'Shift Assignment'],
            ['Leave policy assignments', 'Leave Policy Assignment'], ['Salary assignments', 'Salary Structure Assignment']]],
    ];
    function selectSection(key) {
        const selected = groups.some(group => group[0] === key) ? key : 'all';
        root.find('[data-setup-section]').each(function() { this.hidden = selected !== 'all' && this.dataset.setupSection !== selected; });
        root.find('[data-section-filter]').each(function() { $(this).attr('aria-pressed', String(this.dataset.sectionFilter === selected)); });
    }
    wrapper.select_setup_section = selectSection;
    $(document).off('sr-setup-section.setup').on('sr-setup-section.setup', (event, key) => selectSection(key));
    root.on('click', '[data-section-filter]', function() { selectSection(this.dataset.sectionFilter); });
    function render(data) {
        if (!data.company) {
            root.html(`<section class="hp-empty"><span class="hp-eyebrow">${text('GETTING STARTED')}</span><h2>${text('Set up your company first')}</h2><p>${text('Your policies, holidays and employee assignments will be organised under your company.')}</p>${link('Open company setup', 'Company', 'btn btn-primary')}</section>`);
            return;
        }
        root.html(`
            <header class="hp-hero"><div><span class="hp-eyebrow">${text('PEOPLE OPERATIONS')}</span><h1>${text('Company Setup & Policies')}</h1><p>${text('Set up company rules, connect related settings and assign them to employees.')}</p><span class="hp-company">${esc(data.company)}</span></div><div class="hp-actions">${link('Employee setup', 'Employee', 'btn btn-primary')}</div></header>
            <div class="hp-notice"><div><strong>${text('Configure once, apply through assignments')}</strong><span>${text('Schedules define when people work. Leave policies define entitlement. HR policies define calculation and approval rules. Assignments decide which rules apply to each employee and date.')}</span></div></div>
            <ol class="hp-steps" aria-label="${text('Configuration sequence')}">${[
                ['Configure', 'Review rules and save a policy version.'],
                ['Activate & assign', 'Choose effective dates and employees.'],
                ['Preview & verify', 'Check the applicable policy for an employee.'],
            ].map(([title, description], i) => `<li><span>${i + 1}</span><div><strong>${text(title)}</strong><p>${text(description)}</p></div></li>`).join('')}</ol>
            <nav class="hp-section-filters" aria-label="Setup sections"><button type="button" data-section-filter="all" aria-pressed="true">All sections</button>${groups.map(([key, title])=>`<button type="button" data-section-filter="${key}" aria-pressed="false">${text(title)}</button>`).join('')}</nav>
            <section aria-labelledby="hp-library-title"><div class="hp-section-heading"><div><h2 id="hp-library-title">${text('Configuration library')}</h2><p>${text('Open the existing setup form from the relevant section.')}</p></div></div><div class="hp-grid">${groups.map(([key, title, description, links], i) => `<article class="hp-card" data-setup-section="${key}"><span class="hp-card-number">0${i + 1}</span><h3>${text(title)}</h3><p>${text(description)}</p><div class="hp-card-links">${links.map(([label, type]) => link(label, type)).join('')}</div></article>`).join('')}</div></section>
            <details class="hp-templates hp-administration"><summary><div><strong>${text('Administration & integrations')}</strong><span>${text('Joining, email delivery and attendance devices.')}</span></div></summary><div class="hp-template-content hp-card-links">${[['Joining settings','Joining Settings'],['Email accounts','Email Account'],['HR email settings','HR Email Settings'],['Attendance devices','Attendance Device'],['Employee device mappings','Employee Biometric Mapping']].map(([label,type])=>link(label,type)).join('')}</div></details>
            <details class="hp-templates"><summary><div><strong>${text('Advanced: starter templates')}</strong><span>${text('Editable examples to help with initial setup. They do not activate automatically.')}</span></div><span class="hp-template-label">${text(data.complete ? 'Available' : 'Set up')}</span></summary><div class="hp-template-content">${data.templates.length ? `<div class="hp-template-list">${data.templates.map(row => `<a href="${url(row.doctype)}/${encodeURIComponent(row.name)}"><div><strong>${esc(row.description)}</strong><small>${esc(row.name)}</small></div>${row.status ? `<span class="hp-status">${esc(row.status)}</span>` : '<span aria-hidden="true">↗</span>'}</a>`).join('')}</div>` : `<p>${text('No starter templates have been prepared. You can use your existing policies above, or create editable examples here.')}</p>`}${!data.complete ? `<button class="btn btn-default" data-action="prepare">${text('Prepare missing starter templates')}</button>` : ''}</div></details>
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
            selectSection(frappe.route_options?.section || new URLSearchParams(location.search).get('section'));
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
