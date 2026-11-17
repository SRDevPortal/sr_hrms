/* One consistent navigation shell, retaining Frappe's permission-aware forms and lists. */

(() => {

  const esc = v => frappe.utils.escape_html(String(v ?? ''));

  let shell, lastRoute = '', dashboardRequest = 0;

  const manager = () => ['HR HRO', 'Admin HRO'].includes(frappe.boot?.hro_user_type);

  const link = (label, route) => `<a href="/app/${esc(sr_hrms.hro_route(route))}">${esc(label)}</a>`;

  const companyLabel = () => frappe.boot.hro_company_name || frappe.boot.hro_company;

  function start() {

    const active = !!frappe.boot?.hro_company && !!window.buopsoNavigation && sr_hrms.is_hro_route();

    document.body.classList.toggle('buopso-app', active);

    $('.bp-sidebar,.bp-menu-toggle,.bp-nav-backdrop').toggle(active);

    if (!active) { document.body.classList.remove('bp-nav-open'); return; }

    document.body.classList.add('buopso-app');
    document.title = companyLabel();

    if (!shell) {

      const {tasks, workspaceKeys} = window.buopsoNavigation;

      const titles = {people:'Employees',attendance:'Attendance',leave:'Leave & holidays',payroll:'Payroll',reports:'Reports',setup:'Company setup'};

      const symbols = {people:'◎',attendance:'◷',leave:'▦',payroll:'₹',reports:'▤',setup:'⚙'};

      const groups = manager() ? Object.entries(titles).map(([key,title]) => {

        const route = Object.keys(workspaceKeys).find(r=>workspaceKeys[r]===key);

        return `<details data-section="${key}"><summary><span class="bp-nav-icon" aria-hidden="true">${symbols[key]}</span>${title}<span class="bp-chevron" aria-hidden="true">⌄</span></summary><div>${link('Overview',route)}${tasks[key][2].filter(([, ,r])=>sr_hrms.can_show_task(r)).map(([label,,r])=>link(label,r)).join('')}</div></details>`;

      }).join('') : [

        ['Attendance',[['My attendance','attendance'],['Correct attendance','attendance-correction-hro'],['Attendance permissions','attendance-permission-request'],['Early departure','early-departure-request'],['Overtime requests','overtime-approval'],['Device punch records','employee-checkin']]],

        ['My profile & salary',[['My profile','employee'],['Update my details','employee-profile-change-request'],['My payslips','salary-slip']]],

      ].map(([title,items])=>`<details><summary>${title}<span class="bp-chevron">⌄</span></summary><div>${items.map(([l,r])=>link(l,r)).join('')}</div></details>`).join('');

      shell = $(`<aside class="bp-sidebar" aria-label="Main navigation"><a class="bp-brand" href="/app/hrms"><span class="bp-brand-mark">${esc(companyLabel().slice(0,1))}</span><span><span class="bp-company-name">${esc(companyLabel())}</span><small>PEOPLE WORKSPACE</small></span></a><div class="bp-nav-caption">${manager()?'WORKSPACE':'SELF SERVICE'}</div><nav>${link(manager()?'Dashboard':'My Dashboard','hrms')}${manager()?link('Joining','joining'):''}${link('Warnings & PIP','warnings-pip')}${link('Appointment letters','appointment-letters')}${manager()?link('Letterheads','letterhead-studio'):''}${link(manager()?'Assets':'My assets','asset-management')}${link('Exit & clearance','exit-clearance')}${link('Loans & transfers','employee-requests')}${link('Absence','absence-hro')}${manager()?link('Employee attendance & leave','employee-attendance-summary-hro'):''}${!manager()?link('Holiday calendar','holiday-calendar-hro'):''}${frappe.boot.hro_user_type==='HR HRO'?link('People Committee events','people-event'):''}${groups}${manager()?`<details><summary><span class="bp-nav-icon" aria-hidden="true">⌘</span>Devices<span class="bp-chevron">⌄</span></summary><div>${link('Attendance devices','attendance-device')}${link('Employee mappings','employee-biometric-mapping')}${link('Device sync logs','device-sync-log')}</div></details>`:''}${manager()?`<details><summary>HR settings<span class="bp-chevron" aria-hidden="true">&#8964;</span></summary><div>${link('Policy assignments','hr-policy-assignment')}${link('Attendance permissions','attendance-permission-request')}${link('Early departure','early-departure-request')}${link('Overtime approvals','overtime-approval')}${link('Roster exceptions','work-schedule-exception')}${link('Joining settings','joining-settings')}${link('Email accounts','email-account')}${link('HR email settings','hr-email-settings')}</div></details>`:''}${frappe.boot.hro_user_type==='Admin HRO'?`<details><summary>Administration<span class="bp-chevron">⌄</span></summary><div>${(frappe.boot.employee_owned_hrms_access?link('Employee access','employee'):link('Users & access','manage-users-hro'))}${link('Company settings','company/'+encodeURIComponent(frappe.boot.hro_company))}</div></details>`:''}</nav><footer><span class="bp-company-dot"></span><span><span class="bp-company-name">${esc(companyLabel())}</span><small>${esc(__(frappe.boot.hro_user_type))} workspace</small></span></footer></aside>`).appendTo(document.body);

      const toggle = $('<button type="button" class="bp-menu-toggle" aria-label="Open navigation" aria-expanded="false">☰</button>').appendTo(document.body);

      const backdrop = $('<button class="bp-nav-backdrop" aria-label="Close navigation"></button>').appendTo(document.body);

      function close() { document.body.classList.remove('bp-nav-open'); toggle.attr('aria-expanded','false'); }

      toggle.on('click',()=>{const open=document.body.classList.toggle('bp-nav-open');toggle.attr('aria-expanded',String(open));});

      backdrop.on('click',close);

      shell.on('click','a',function(e) {
        close();
        // Do not let a stale global keyboard flag turn normal sidebar clicks
        // into new windows. Actual modified clicks keep browser behaviour.
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || (e.button != null && e.button !== 0)) {
          e.stopPropagation();
          return;
        }
        const url = new URL(this.href, window.location.href);
        if (url.origin !== window.location.origin || !url.pathname.startsWith('/app/')) return;
        e.preventDefault();
        e.stopPropagation();
        frappe.open_in_new_tab = false;
        frappe.route_options = Object.fromEntries(url.searchParams);
        frappe.route_hash = url.hash || null;
        frappe.set_route(url.pathname);
      });

      $(document).on('keydown.bp',e=>{if(e.key==='Escape') close();});

    }

    const path = decodeURIComponent(location.pathname).replace(/^\/app\//,'');

    if (lastRoute !== path) {

      lastRoute = path;

      shell.find('a').removeAttr('aria-current');

      const matches = shell.find('nav a').filter((_,a)=>{

        const r=decodeURIComponent(a.pathname).replace(/^\/app\//,'');return path===r || path.startsWith(r+'/');

      });

      matches.attr('aria-current','page').parents('details').prop('open',true);

    }

    if(frappe.boot.hro_user_type === "HR HRO") $(".page-container:visible .hr-home-dashboard").addClass("hr-dashboard-polished");

    enhanceDashboard();

    enhanceHrPeople();

    enhancePeoplePanel();

  }

  async function enhanceHrPeople(){

    const panel=$('.page-container:visible .hr-home-dashboard:not(.hr-employee-dashboard)');

    if(!manager()||!panel.length||panel.find('.hr-people-metrics').length)return;

    const box=$('<section class="hr-people-metrics bp-panel"><p>Loading people overview...</p></section>');panel.append(box);

    try{const {message:d}=await frappe.call('sr_hrms.api.hr_overview.overview');if(!box[0].isConnected)return;

    box.html(`<div class="hr-people-heading"><h3>People overview</h3><a href="/app/employee-attendance-summary-hro">Employee attendance &amp; leave</a></div><div class="hr-metric-grid"><div><span>Active employees</span><strong>${d.active}</strong><small>Active and on-leave employees</small></div><div><span>Gender ratio</span><div class="hr-gender-list">${Object.entries(d.gender).map(([k,v])=>`<p>${esc(k)} <b>${v}</b> <small>(${d.active?Math.round(v*100/d.active):0}%)</small></p>`).join('')||'No employees'}</div></div><div><span>New joiners</span><strong>${d.joiners.length}</strong><small>Last 30 days</small></div></div><div class="hr-people-details"><section><h4>Recent joiners</h4>${d.joiners.map(p=>`<p><a href="/app/employee/${encodeURIComponent(p.name)}">${esc(p.full_name)}</a><small>Joined ${esc(frappe.datetime.str_to_user(p.date))}</small></p>`).join('')||'<p>No new joiners in the last 30 days.</p>'}</section><details><summary>Recent activity <small>Latest record updates</small></summary><div>${d.activity.map(a=>`<p><a href="/app/${sr_hrms.hro_route(frappe.router.slug(a.doctype))}/${encodeURIComponent(a.name)}">${esc(__(a.doctype))}${a.employee_name||a.full_name?' - '+esc(a.employee_name||a.full_name):''}</a><small>${esc(a.status||'Updated')} | ${esc(a.modified)} | ${esc(a.modified_by)}</small></p>`).join('')||'<p>No recent activity.</p>'}</div></details></div>`);

    }catch(e){box.text('People overview could not load. Refresh the page to retry.');}

  }

  async function enhancePeoplePanel() {

    const panel=$('.page-container:visible .hr-home-dashboard');

    if(!panel.length || panel.find('.bp-people-events').length) return;

    const box=$('<section class="bp-people-events bp-panel" aria-label="People Committee and reminders"><h3>People Committee & birthdays</h3><div class="bp-events-list">Loading events?</div><h3>My notifications</h3><a href="/app/hr-message">View all notifications</a><div class="bp-messages-list">Loading notifications?</div></section>').appendTo(panel);

    if(frappe.boot.hro_user_type==='HR HRO') box.find('h3').first().after('<p><a class="btn btn-default" href="/app/people-event">Manage events</a></p>');

    try {

      const [events,messages]=await Promise.all([

        frappe.call({method:'sr_hrms.services.people_events.upcoming'}),

        frappe.call({method:'sr_hrms.services.people_notifications.inbox'})]);

      if(!box[0].isConnected)return;

      box.find('.bp-events-list').html(events.message.length?events.message.map(e=>`<div class="bp-holiday-row"><span class="bp-date-chip">${esc(frappe.datetime.str_to_user(e.date))}</span><div><strong>${esc(e.title)}</strong><small style="display:block">${esc(e.kind)}${e.details && e.kind!=='Birthday'?' ? '+esc(e.details):''}</small></div></div>`).join(''):'<p>No events or birthdays in the next 30 days.</p>');

      box.find('.bp-messages-list').html(messages.message.length?messages.message.map(m=>`<div class="bp-holiday-row"><div><strong>${esc(m.subject)}</strong><p>${esc(m.message)}</p><small>Email: ${esc(m.email_status)}</small></div></div>`).join(''):'<p>No notifications yet.</p>');

    } catch(e){box.find('.bp-events-list,.bp-messages-list').text('Could not load. Refresh this page to retry.');}

  }

  async function enhanceDashboard() {

    const panel = $('.page-container:visible .hr-home-dashboard:not(.hr-employee-dashboard)');

    if (!manager() || !panel.length || panel.find('.bp-live-dashboard').length) return;

    const section = $('<section class="bp-live-dashboard" aria-label="Today at a glance"><div class="bp-loading" role="status">Loading your company overview…</div></section>');

    panel.find('.hr-dashboard-header').after(section);

    const token = ++dashboardRequest;

    try {

      const {message:data} = await frappe.call({method:'sr_hrms.api.daily_overview.get_workspace_overview'});

      if(token!==dashboardRequest || !section[0].isConnected) return;

      const rows=data.attendance.employees;

      const totals=[['Team today',rows.length,'all'],['Present',rows.filter(r=>['Present','Checked In'].includes(r.status)).length,'present'],['Not checked in',rows.filter(r=>r.status==='Not Yet Checked In').length,'pending'],['On leave',rows.filter(r=>r.status==='On Leave').length,'leave'],['Absent',rows.filter(r=>r.status==='Absent').length,'absent'],['Half day',rows.filter(r=>r.status==='Half Day').length,'half']];

      const pending=data.pending.reduce((sum,r)=>sum+r.count,0);

      section.html(`<div class="bp-overview-heading"><h3>Today at a glance</h3><span>${esc(frappe.datetime.str_to_user(data.attendance.date))}</span><button class="btn btn-xs btn-default bp-refresh">Refresh</button></div><div class="bp-stat-grid">${totals.map(([label,count,key])=>`<a class="bp-stat bp-stat-${key}" href="/app/todays-attendance-hro?group=${key}"><span>${label}</span><strong>${count}</strong><small>View employees ↗</small></a>`).join('')}</div><div class="bp-dashboard-columns"><section class="bp-panel"><header><h3>Needs your attention</h3><span class="bp-count">${pending}</span></header>${data.pending.map(r=>`<button type="button" class="bp-approval-row" data-doctype="${esc(r.doctype)}"><span>${esc(r.label)}</span><span><b>${r.count}</b> <span aria-hidden="true">→</span></span></button>`).join('')}<p class="bp-panel-note">${pending?'Open a category to review pending requests.':'You’re up to date. No pending requests.'}</p></section><section class="bp-panel"><header><h3>Upcoming holidays</h3><a href="/app/holiday-calendar-hro">Calendar ↗</a></header>${data.holidays.length?data.holidays.slice(0,4).map(h=>`<div class="bp-holiday-row"><span class="bp-date-chip">${esc(frappe.datetime.str_to_user(h.holiday_date))}</span><span>${esc(h.description)}</span></div>`).join(''):'<p class="bp-empty">No more holidays this month.<br><a href="/app/holiday-calendar-hro">Browse the holiday calendar →</a></p>'}<p class="bp-panel-note">Company holiday calendar · This month</p></section></div>`);

      // Put actionable work first; zero-count categories stay available on demand.

      section.find('.bp-dashboard-columns .bp-panel').first().remove();

      section.find('.bp-dashboard-columns').addClass('bp-holidays-only');

      const inbox = $(`<section class="bp-pending-work" aria-label="Pending HR work"><header><div><span class="bp-people-eyebrow">YOUR TO-DO LIST</span><h3>Pending HR work <span class="bp-count">${pending}</span></h3><p>Requests to review and tasks to complete. Counts include all pending dates.</p></div><button type="button" class="btn btn-default bp-pending-toggle" aria-pressed="false">Show all categories</button></header><div class="bp-pending-groups"></div><p class="bp-panel-note">Counts are records or tasks, not unique employees. Use Refresh to get the latest counts.</p></section>`);

      section.prepend(inbox);

      let showAll = false;

      function renderPending() {

        const container = inbox.find('.bp-pending-groups').empty();

        for (const group of [...new Set(data.pending.map(row => row.group))]) {

          const rows = data.pending.map((row,index)=>({...row,index})).filter(row=>row.group===group && (showAll || row.count>0));

          if (!rows.length) continue;

          const block = $('<section><h4></h4><div class="bp-pending-grid"></div></section>');

          block.find('h4').text(group);

          rows.sort((a,b)=>b.count-a.count).forEach(row=>block.find('.bp-pending-grid').append(`<button type="button" class="bp-pending-task ${row.count?'has-pending':''}" data-task="${row.index}"><span><strong>${esc(row.label)}</strong><small>${esc(row.hint)}</small></span><span class="bp-pending-number">${row.count}<small>${row.count?'pending':'pending'}</small></span></button>`));

          container.append(block);

        }

        if (!container.children().length) container.append('<p class="bp-empty" role="status">You are up to date. No pending requests or follow-up records in these categories.</p>');

        inbox.find('.bp-pending-toggle').text(showAll?'Show pending only':'Show all categories').attr('aria-pressed',String(showAll));

      }

      inbox.on('click','[data-task]',function(){const task=data.pending[Number(this.dataset.task)];frappe.set_route('List',task.doctype,task.filters);});

      inbox.find('.bp-pending-toggle').on('click',()=>{showAll=!showAll;renderPending();});

      renderPending();

      section.find('.bp-stat').on('click',function(){sessionStorage.setItem('bpAttendanceGroup',new URL(this.href).searchParams.get('group'));});

      const off=rows.filter(r=>['Weekly Off','Holiday'].includes(r.status)).length;

      if(off) section.find('.bp-stat-grid').after($('<p class="bp-panel-note"></p>').text(`${off} employee(s) have a weekly off or holiday today.`));

      section.find('.bp-refresh').on('click',()=>{section.remove();enhanceDashboard();});

    } catch(e) { section.html('<p role="alert">Overview could not be loaded. <button class="btn btn-sm btn-default">Try again</button></p>').find('button').on('click',()=>{section.remove();enhanceDashboard();}); }

  }

  frappe.ui.form.on('Company', {after_save(frm) {

    if (frm.doc.name !== frappe.boot?.hro_company) return;

    frappe.boot.hro_company_name = frm.doc.company_name;
    document.title = frm.doc.company_name;

    $('.bp-sidebar .bp-company-name').text(companyLabel());

    $('.bp-sidebar .bp-brand-mark').text(companyLabel().slice(0,1));

  }});

  frappe.ui.form.on('Employee HRO', {refresh(frm) {

    if (!frappe.boot?.hro_company || frm.is_new()) return;

    const wrapper=$(frm.$wrapper).find('.form-layout').first();

    wrapper.find('.bp-employee-overview').remove();

    const links=[['Attendance','Attendance'],['Leave','Leave Application'],['Working days','Work Schedule Assignment'],['Shift timings','Shift Assignment'],['Payslips','Salary Slip']];

    if(manager()) links.push(['Leave policy','Leave Policy Assignment'],['Salary setup','Salary Structure Assignment']);

    const summary=$(`<section class="bp-employee-overview"><div class="bp-profile-heading"><span class="bp-profile-avatar">${esc((frm.doc.full_name||'?').split(/\s+/).slice(0,2).map(v=>v[0]).join(''))}</span><div><h2>${esc(frm.doc.full_name)}</h2><p>${esc(frm.doc.employee_code)} · ${esc(frm.doc.status)} · Joined ${esc(frappe.datetime.str_to_user(frm.doc.current_company_joining_date))}</p></div></div><nav aria-label="Employee records">${links.map(([label,dt])=>`<button class="btn btn-default btn-sm" type="button" data-doctype="${dt}">${label} ↗</button>`).join('')}</nav></section>`).prependTo(wrapper);

    summary.find('button').on('click',function(){frappe.set_route('List',this.dataset.doctype==='Employee Payroll Profile'?'Salary Structure Assignment':this.dataset.doctype,{employee:frm.doc.name});});

    if(manager()) {

      const employee=frm.doc.name;

      const setup=$('<div class="bp-onboarding" role="status">Checking employee setup…</div>').appendTo(summary);

      frappe.call({method:'sr_hrms.api.daily_overview.get_onboarding_overview',args:{employee}}).then(({message:data})=>{

        if(!summary[0].isConnected || frm.doc.name!==employee) return;

        const complete=1+data.steps.filter(s=>s.complete).length;

        setup.html(`<header><strong>Employee setup · ${complete} of 6 complete</strong><span>As of ${esc(frappe.datetime.str_to_user(data.date))}</span></header><div class="bp-setup-steps"><span class="bp-step is-complete">✓ Employee created</span>${data.steps.map(s=>`<button type="button" class="bp-step ${s.complete?'is-complete':''}" data-step="${esc(s.doctype)}">${s.complete?'✓':'○'} ${esc(s.label)}<small>${s.complete?'Assigned':'Needs setup'}</small></button>`).join('')}</div>`);

        setup.find('button').on('click',function(){frappe.set_route('List',this.dataset.step==='Employee Payroll Profile'?'Salary Structure Assignment':this.dataset.step,{employee});});

      }).catch(()=>setup.text('Setup could not be loaded. Use the employee record links above.'));

    }

  }});

  $(document).on('page-change buopso-home-ready',()=>setTimeout(start,250));

  $(()=>setTimeout(start,350));

})();
