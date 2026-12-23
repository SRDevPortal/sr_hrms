frappe.pages['payroll-readiness'].on_page_load = function (wrapper) {
    if (window.sr_hrms?.hro_routes) sr_hrms.hro_routes['payroll-readiness'] = 'payroll-readiness';
    $(document).trigger('buopso-home-ready');
    const page = frappe.ui.make_app_page({parent: wrapper, title: __('Payroll readiness'), single_column: true});
    $(wrapper).addClass('pr-workspace');
    const root = $('<section class="pr-checks">').appendTo(page.main);
    const esc = v => frappe.utils.escape_html(String(v ?? ''));
    const month = frappe.datetime.get_today().slice(0, 7);
    const metrics = {payable_days:'Payable days', gross_pay:'Gross', total_deduction:'Deductions',
        net_pay:'Net pay', employer_contribution_total:'Employer contributions', pf_employee_contribution:'Employee PF',
        pf_employer_contribution:'Employer PF', esi_employee:'Employee ESIC', esi_employer:'Employer ESIC', tds_amount:'TDS', total_ctc:'CTC'};
    let data, version = 0, visible = [], tab = 'Checks';
    const money = n => n == null ? '—' : Number(n).toLocaleString('en-IN', {minimumFractionDigits:2, maximumFractionDigits:2});
    root.html(`<style>
        .pr-checks{max-width:1240px;padding-top:32px;margin:12px auto 45px;color:var(--text-color)}
        .pr-checks .pr-flex{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
        .pr-checks .pr-spread{justify-content:space-between}
        .pr-checks .pr-muted{font-size:13px;color:var(--text-muted);display:block}
        .pr-checks .pr-panel,.pr-checks .pr-card{background:var(--card-bg);border:1px solid var(--border-color);border-radius:12px}
        .pr-checks .pr-card{padding:16px;text-align:left;color:inherit}
        .pr-checks .pr-card[data-k="Blocked"] strong{color:#c7374c}
        .pr-checks .pr-card[data-k="Review"] strong{color:#bc7007}
        .pr-checks .pr-card[data-k="Clear"] strong{color:#008760}
        .pr-checks .pr-card strong{display:block;font-size:25px;margin-top:6px}
        .pr-checks .pr-grid{display:grid;gap:12px;grid-template-columns:repeat(4,minmax(0,1fr));margin:18px 0}
        .pr-checks .pr-card:hover,.pr-checks .pr-card[aria-pressed=true]{border-color:#5084cd;box-shadow:0 0 0 1px #5084cd}
        .pr-checks .pr-tools{padding:14px}
        .pr-checks .pr-input{width:auto;min-height:34px;max-width:100%;background:var(--control-bg);border-radius:7px;border:1px solid var(--border-color);padding:6px 10px;color:inherit}
        .pr-checks .pr-tag{display:inline-block;border-radius:6px;padding:4px 8px;font-size:12px;font-weight:600;background:var(--control-bg)}
        .pr-checks .pr-good{color:#086247;background:#dcf6eb}
        .pr-checks .pr-bad{color:#a52236;background:#ffe8eb}
        .pr-checks .pr-review{color:#854907;background:#fff1cd}
        .pr-checks .pr-table{overflow:auto;max-height:62vh}
        .pr-checks table{width:100%;border-collapse:separate;border-spacing:0;text-align:left;font-size:13px}
        .pr-checks td,.pr-checks th{padding:13px 15px;border-top:1px solid var(--border-color);vertical-align:top}
        .pr-checks th{position:sticky;top:0;background:var(--subtle-fg);font-weight:500;z-index:1;white-space:nowrap}
        .pr-checks .pr-num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
        .pr-checks .pr-link{border:0;background:transparent;padding:0;font-weight:600;color:var(--text-color);text-align:left;text-decoration:underline;text-underline-offset:3px}
        .pr-checks .pr-note{background:var(--subtle-fg);padding:12px 16px;border-radius:8px;margin:12px 0}
        .pr-checks .pr-tab{border:0;background:transparent;padding:9px 3px;color:inherit}
        .pr-checks .pr-tab[aria-pressed=true]{border-bottom:3px solid #3974c9;font-weight:600}
        @media(max-width:680px){
          .pr-workspace .page-head .title-area,.pr-workspace .page-head .title-text{max-width:none!important;width:auto!important;flex:1}
          .pr-checks .pr-table{max-height:none}
          .pr-checks table,.pr-checks tbody,.pr-checks tr{display:block}
          .pr-checks tr{border-top:1px solid var(--border-color);padding:8px}
          .pr-checks thead{display:none}
          .pr-checks tbody td{display:flex;justify-content:space-between;gap:8px;align-items:start;text-align:right;border:0;padding:5px;flex-wrap:wrap}
          .pr-checks td[data-label]::before{content:attr(data-label);color:var(--text-muted);margin-right:auto}
          .pr-checks .pr-search{width:100%}
          .pr-checks .pr-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.pr-checks .pr-card{padding:10px}.pr-checks .pr-tools{padding:10px}.pr-checks td,.pr-checks th{padding:9px}}
    </style>
    <div class="pr-flex pr-spread"><div><h4 class="pr-owner">Monthly checks</h4><div class="pr-muted pr-caption"></div></div>
    <div class="pr-flex"><input class="pr-input" type="month" aria-label="Payroll month" value="${month}">
    <button class="btn btn-default pr-refresh">Refresh</button></div></div>
    <div class="pr-feedback" role="status"></div><div class="pr-results" hidden>
    <div class="pr-grid"></div>
    <div class="pr-panel">
    <div class="pr-flex pr-spread pr-tools"><div class="pr-flex">
    <button class="pr-tab">Checks</button><button class="pr-tab">Reconciliation</button></div>
    <div class="pr-flex"><input class="pr-input pr-search" type="search" aria-label="Search employees" placeholder="Name, ID or department">
    <select class="pr-input pr-filter" aria-label="Filter results"></select>
    <button class="btn btn-default pr-download">Export CSV</button></div></div>
    <div class="pr-table"></div><div class="pr-tools pr-muted pr-count"></div></div>
    <div class="pr-note pr-muted">Open an employee for details. Bank checks cover field format only. PF and ESIC follow configured rules. Confirm coverage with HR before payment.</div>
    <div class="pr-flex"><a class="btn btn-default" href="/app/attendance-range">Review attendance</a>
    <a class="btn btn-default" href="/app/salary-structure-assignment">Salary setup</a>
    <a class="btn btn-primary" href="/app/payroll-entry">Payroll entries</a></div></div>`);
    const find = sel => root.find(sel);
    const tag = label => {
        const tone = ['Blocked','Variance','Duplicate','Missing'].includes(label) ? 'bad' :
            ['Clear','Matched'].includes(label) ? 'good' : ['Review','Unchecked'].includes(label) ? 'review' : 'neutral';
        return `<span class="pr-tag pr-${tone}">${esc(label)}</span>`;
    };
    function render() {
        if (!data) return;
        const query = find('.pr-search').val().trim().toLowerCase(), filter = find('.pr-filter').val();
        const audit = tab === 'Reconciliation';
        find('.pr-tab').each(function(){ $(this).attr('aria-pressed', $(this).text() === tab); });
        visible = data.rows.filter(r => [r.employee_name,r.employee,r.department].join(' ').toLowerCase().includes(query)
            && (!filter || filter === r.result || filter === r.match));
        const headers = audit ? ['Employee','Slip','Expected net','Saved net','Difference'] :
            ['Employee','Result','Missing days','Bank','PF / ESIC','Next action'];
        const rows = visible.map((r,i) => {
            const name = `<td><button class="pr-link" data-row="${i}">${esc(r.employee_name)}</button>
                <span class="pr-muted">${esc(r.employee)} · ${esc(r.state)}</span></td>`;
            const delta = r.expected && r.actual ? r.actual.net_pay - r.expected.net_pay : null;
            const issues = [...r.errors, ...r.warnings];
            return audit ? `<tr>${name}<td>${tag(r.match)}</td>${[r.expected?.net_pay,r.actual?.net_pay,delta].map(n=>`<td class="pr-num">${money(n)}</td>`).join('')}</tr>` :
                `<tr>${name}<td>${tag(r.result)}</td><td>${!r.dates_checked?'—':r.missing.length}</td>
                <td>${esc(r.bank)}</td><td>${esc(r.pf)} / ${esc(r.esi)}</td>
                <td>${esc(issues[0] || (r.result==='Excluded'?'Outside scope':'No issues found'))}
                ${issues.length>1?`<button class="pr-link" data-row="${i}">+${issues.length-1} more</button>`:''}</td></tr>`;
        });
        const paired = visible.filter(r=>r.expected && r.actual);
        const sum = field => paired.reduce((total,r)=>total+r[field].net_pay,0);
        if (audit && paired.length) rows.push(`<tr><td colspan="2"><b>Comparable total · ${paired.length}</b></td>${[sum('expected'),sum('actual'),sum('actual')-sum('expected')].map(n=>`<td class="pr-num"><b>${money(n)}</b></td>`).join('')}</tr>`);
        find('.pr-table').html(rows.length ? `<table><thead><tr>${headers.map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>` : '<p class="pr-tools">No employees match this view.</p>');
        find('tbody tr').each(function(){
            const cells = $(this).children();
            cells.each(function(i){
                if (i) $(this).attr('data-label',headers[i + (cells.length===4?1:0)]);
            });
        });
        find('.pr-card').each(function(){ $(this).attr('aria-pressed',$(this).attr('data-k')===filter); });
        find('.pr-count').text(`${visible.length} of ${data.rows.length} employees${audit?' · '+data.currency+' · Saved minus expected. Totals include comparable slips only.':''}`);
        find('.pr-download').prop('disabled', !visible.length);
    }
    function show(r) {
        const dialog = new frappe.ui.Dialog({title:__('Employee review'),size:'large',fields:[{fieldtype:'HTML',fieldname:'details'}]});
        const id = encodeURIComponent(r.employee);
        const list = [...r.errors,...r.warnings].map(x=>`<li>${esc(x)}</li>`).join('');
        dialog.fields_dict.details.$wrapper.html(`<h4>${esc(r.employee_name)} · ${esc(r.employee)}</h4>
            <p>${esc(r.state)} · ${esc(r.result)} · Attendance ${r.closed?'closed':'open'} · ${esc(data.month)} · ${esc(data.currency)}</p>
            <ul>${list}</ul>${r.missing.length?`<p>Missing working dates<br>${r.missing.map(esc).join(', ')}</p>`:''}
            <div style="overflow:auto"><table class="table table-bordered"><tr><th>Component</th><th>Expected</th><th>Saved</th><th>Difference</th></tr>
            ${Object.entries(metrics).map(([k,label])=>`<tr><td>${label}</td><td>${money(r.expected?.[k])}</td><td>${money(r.actual?.[k])}</td><td>${money(r.expected&&r.actual?r.differences[k]||0:null)}</td></tr>`).join('')}</table></div>
            <a class="btn btn-default" href="/app/employee/${id}">Employee</a>
            <a class="btn btn-default" href="/app/employee-payroll-profile?employee=${id}">Payroll profile</a>
            <a class="btn btn-default" href="/app/attendance?employee=${id}">Attendance</a>
            ${r.slip?`<a class="btn btn-default" href="/app/salary-slip/${encodeURIComponent(r.slip)}">Salary slip</a>`:''}`);
        dialog.show();
    }
    async function refresh() {
        const ticket = ++version, value = find('[type=month]').val();
        data = null;
        visible = [];
        find('.pr-results').prop('hidden', true);
        find('.pr-feedback').text(value?'Checking payroll records…':'Select a valid month.');
        if (!value) return;
        try {
            const response = await frappe.call({method:'sr_hrms.services.payroll_readiness.dashboard',args:{month:value},type:'GET'});
            if (ticket !== version) return;
            data = response.message;
            find('.pr-owner').text(data.company);
            find('.pr-caption').text((data.strict?'Strict checks enabled':'Advisory checks')+' · '+(data.complete?'Completed month':'Month open · estimated amounts only'));
            const inScope = data.rows.filter(r=>r.state!=='Excluded');
            const closure = inScope.filter(r=>r.closed).length+' of '+inScope.length+' employees covered by closed attendance.';
            const info = data.through.slice(0,7) === value ? 'Attendance checked through '+data.through+'.' : 'No completed dates in this month.';
            find('.pr-feedback').html(`<div class="pr-note">${esc(info)} ${data.complete?closure:'Final payroll requires month-end.'}${data.issues.map(x=>`<div>${tag('Blocked')} ${esc(x)}</div>`).join('')}</div>`);
            find('.pr-filter').html('<option value="">All results</option>'+['Blocked','Review','Clear','Excluded','Matched','Variance','Missing','Duplicate','Unchecked','No slip'].map(k=>`<option>${k}</option>`).join(''));
            find('.pr-grid').html(['','Blocked','Review','Clear'].map(k=>`<button class="pr-card" data-k="${k}"><span>${k||'All employees'}</span><strong>${data.rows.filter(r=>!k||r.result===k).length}</strong></button>`).join(''));
            find('.pr-results').prop('hidden', false);
            render();
        } catch {
            if (ticket === version) find('.pr-feedback').text('Could not load payroll. Check access and refresh.');
        }
    }
    function download() {
        const quote = v => {
            const s = String(v ?? '');
            return '"' + (typeof v==='string' && /^[\s]*[=+@-]/.test(s)?"'":"") + s.replace(/"/g,'""') + '"';
        };
        const cols = Object.keys(metrics);
        const csv = [['Month','Currency','Attendance closed','Employee ID','Name','Result','Status','Bank','PF','ESIC','Missing dates','Findings','Slip','Match',
            ...cols.flatMap(k=>['Expected ','Saved ','Difference '].map(prefix=>prefix+metrics[k]))],
            ...visible.map(r=>[data.month,data.currency,r.closed?'Yes':'No',r.employee,r.employee_name,r.result,r.state,r.bank,r.pf,r.esi,
                r.missing.join(' '),[...r.errors,...r.warnings].join(' | '),r.slip,r.match,
                ...cols.flatMap(k=>[r.expected?.[k],r.actual?.[k],r.expected&&r.actual?r.differences[k]||0:null])])];
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob(['\ufeff'+csv.map(row=>row.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
        a.download = 'payroll-review-'+data.month+'.csv';
        a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    }
    root.on('click','.pr-refresh',refresh).on('change','[type=month]',refresh)
        .on('click','.pr-tab',function(){tab=$(this).text();render();})
        .on('click','.pr-card',function(){find('.pr-filter').val($(this).attr('data-k')).trigger('change');})
        .on('change','.pr-filter',render).on('input','.pr-search',render)
        .on('click','[data-row]',function(){show(visible[Number($(this).attr('data-row'))]);})
        .on('click','.pr-download',download);
    wrapper.refreshPayroll = refresh;
};
frappe.pages['payroll-readiness'].on_page_show = wrapper => wrapper.refreshPayroll();
