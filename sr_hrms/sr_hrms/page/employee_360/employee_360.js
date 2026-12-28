frappe.pages['employee-360'].on_page_load = function(wrapper) {
    if (window.sr_hrms?.hro_routes) sr_hrms.hro_routes['employee-360']='employee-360';
    $(document).trigger('buopso-home-ready');
    const page = frappe.ui.make_app_page({ parent:wrapper, title:__('Employee 360°'), single_column:true });
    $(wrapper).addClass('employee360-page');
    const root = $('<div class="e360">').appendTo(page.main);
    const esc = v => frappe.utils.escape_html(String(v ?? ''));
    const date = v => v ? frappe.datetime.str_to_user(String(v).slice(0,10)) : '—';
    const money = (n,c) => n == null ? '—' : new Intl.NumberFormat('en-IN',{style:'currency',currency:c||'INR'}).format(n);
    const tabs = ['Overview','Attendance','Leave','Salary','Documents','History'];
    let data, ticket=0, tab='Overview', setting=false;
    root.html(`<style>
    .e360{padding:52px 0 45px;max-width:1220px;margin:auto;color:var(--text-color);font-size:14px}
    .employee360-page .page-head .title-area,.employee360-page .page-head .title-text{max-width:none!important;flex:1;width:auto!important}
    .e360 .picker:before{content:"Employee";display:block;font-weight:550;margin-bottom:5px}
    .e360 .identity .flexline{flex-basis:280px!important}
    .e360 .flexline{display:flex;align-items:center;flex-wrap:wrap;gap:12px;justify-content:space-between}
    .e360 .picker{width:min(100%,370px)} .e360 .picker .form-group{margin:0}
    .e360 .month{padding:7px 10px;border-radius:8px;background:var(--control-bg);color:inherit;border:1px solid var(--border-color)}
    .e360 .panel360,.e360 .identity{border-radius:15px;padding:20px;background:var(--card-bg);border:1px solid var(--border-color);min-width:0}
    .e360 .identity{margin:18px 0 0;background:linear-gradient(112deg,#162e52,#204c6b);color:white;padding:24px}
    .e360 .avatar360{border-radius:50%;width:60px;height:60px;display:grid;place-items:center;background:#daf6f2;color:#155c63;font-weight:650;font-size:21px}
    .e360 .identity .caption{color:#d6e6ef;margin-top:5px;overflow-wrap:anywhere}
    .e360 .name360{font-weight:600;font-size:22px;overflow-wrap:anywhere;line-height:1.35}
    .e360 .tag360{background:#e0f5eb;color:#146349;padding:4px 9px;font-size:12px;font-weight:600;border-radius:7px;display:inline-block}
    .e360 .attention{color:#925414;background:#fff0d2}
    .e360 .tabs360{margin:14px 0 18px;display:flex;gap:22px;overflow:auto;border-bottom:1px solid var(--border-color)}
    .e360 .tabs360 button{border:0;border-bottom:3px solid transparent;padding:12px 2px;color:var(--text-muted);background:none;white-space:nowrap}
    .e360 .tabs360 button[aria-pressed=true]{color:var(--text-color);border-color:#258085;font-weight:600}
    .e360 .grid360{display:grid;grid-template-columns:1fr 1fr;gap:16px}
    .e360 .stat360{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:16px}
    .e360 .stat360 strong{display:block;font-size:25px;margin-top:5px}
    .e360 .item360{padding:12px 0;border-bottom:1px solid var(--border-color);overflow-wrap:anywhere}
    .e360 .item360:last-child{border:0;padding-bottom:0}
    .e360 .subtitle{color:var(--text-muted);font-size:13px}
    .e360 .label360{font-weight:600;font-size:16px;margin-bottom:8px}
    .e360 .link360{font-weight:550;color:#2975be;border:none;background:none;padding:0}
    .e360 .scroll360{overflow:auto;max-height:550px}
    .e360 table{width:100%;white-space:nowrap}
    .e360 td,.e360 th{padding:12px;border-bottom:1px solid var(--border-color);text-align:left}
    .e360 th{position:sticky;top:0;background:var(--subtle-fg)}
    @media(max-width:760px){.e360 .grid360{grid-template-columns:1fr}.e360 .stat360{grid-template-columns:1fr 1fr}.e360 .panel360,.e360 .identity{padding:14px}.e360 .tabs360{gap:12px;flex-wrap:wrap}.e360 .tabs360 button{padding:6px 2px}.e360 .name360{font-size:18px}}
    </style><div class="flexline"><div class="picker"></div><div class="flexline">
    <input class="month" aria-label="Profile month" type="month" value="${frappe.datetime.get_today().slice(0,7)}">
    <button class="btn btn-default reload360">Refresh</button></div></div>
    <div class="out360" aria-live="polite"></div>`);
    const out=root.find('.out360');
    const picker=frappe.ui.form.make_control({parent:root.find('.picker'),render_input:true,only_input:true,
        df:{fieldtype:'Link',fieldname:'employee',options:'Employee',placeholder:__('Search employee name or ID'),
            get_query:()=>({query:'sr_hrms.api.employee_search.search'}),
            onchange:()=>{if(setting)return;const id=picker.get_value();frappe.set_route('employee-360',...(id?[id]:[]));}}});
    const caption = text => `<div class="subtitle">${esc(text)}</div>`;
    const panel = (title,html) => `<section class="panel360"><div class="label360">${esc(title)}</div>${html}</section>`;
    const link = (url,label) => `<a class="link360" href="${esc(url)}">${esc(label)}</a>`;
    const item = (label,value) => `<div class="flexline item360"><span>${esc(label)}</span><b>${esc(value || '—')}</b></div>`;
    const tag = (text,alert=false)=>`<span class="tag360 ${alert?'attention':''}">${esc(text)}</span>`;
    const grid = (...items)=>`<div class="grid360">${items.join('')}</div>`;
    const table=(rows,cols,fn)=>!rows?caption('Access restricted'):!rows.length?caption('No records for this view.'):
        `<div class="scroll360"><table><thead><tr>${cols.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${fn(r).map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
    const timeline=rows=>rows.length?rows.map(r=>`<div class="flexline item360"><div>${link(r.url,r.title)}${caption(r.section+' · '+date(r.modified))}</div>${tag(r.status,true)}</div>`).join(''):caption('No linked records available.');
    function assign(check){
        const snapshot=data;
        return sr_hrms.assign_from_profile(data,check,()=>snapshot===data && frappe.get_route()[1]===snapshot.employee.name,load);
    }
    function render(){
        const d=data,e=d.employee,c=d.counts;
        const stats=d.attendance?`<div class="stat360">${['Present','Absent','Half Day','Weekly Off'].map(k=>`<div class="panel360">${caption(k)}<strong>${c[k]||0}</strong></div>`).join('')}</div>`:'';
        const empUrl='/app/employee/'+encodeURIComponent(e.name);
        const checks=d.checks.map((r,i)=>`<div class="flexline item360"><span>${esc(r.label)}</span>
            <div class="flexline">${tag(r.state,['Missing','Review'].includes(r.state))}${r.state==='No manual allocation due'?'':r.url?link(r.url,'View'):`<button class="link360" data-setup="${i}">${r.can_assign?"Assign":"Review"}</button>`}</div></div>`).join('');
        let body;
        if(tab==='Overview'){
            const info=[['Department',e.department],['Designation',e.designation],['Joining date',date(e.date_of_joining)],
                ['Employment type',e.employment_type],['Reports to',e.reports_to],['Branch',e.branch],['Work email',e.company_email],['Phone',e.cell_number]];
            if(e.relieving_date)info.push(['Relieving date',date(e.relieving_date)]);
            body=stats+grid(panel('Employment',info.map(x=>item(...x)).join('')),
                panel('Setup checks',caption(d.in_scope?'Effective on '+date(d.as_of):'Outside employment period')+checks+
                `<div class="item360">${link('/app/payroll-readiness','Open payroll readiness →')}</div>`))+
                '<br>'+panel('Recent activity',timeline(d.records.slice(0,3)));
        }else if(tab==='Attendance'){
            body=stats+panel('Daily attendance',caption('Recorded dates only. A missing record does not count as an absence.')+
                table(d.attendance,['Date','Status','Hours','Source','Processing'],r=>[link(r.url,date(r.attendance_date)),esc(r.attendance_status),esc(r.working_hours),esc(r.source),esc(r.processing_status)]));
        }else if(tab==='Leave'){
            body=panel('Leave allocations',caption('Current balances for allocations active on '+date(d.as_of))+
                table(d.balances,['Leave type','Used','Balance','Valid through'],r=>[link(r.url,r.leave_type_label),esc(r.used_leaves),esc(r.balance_leaves),date(r.to_date)]))+
                '<br>'+panel('Leave requests',table(d.leaves,['Leave type','From','To','Days','Status'],r=>[link(r.url,r.leave_type_label),date(r.from_date),date(r.to_date),esc(r.total_leave_days),esc(r.status)]));
        }else if(tab==='Salary'){
            body=panel('Salary assignment · '+date(d.as_of),table(d.salary,['Basis','Monthly gross','Annual CTC','Effective from'],r=>[link(r.url,r.salary_basis),money(r.monthly_gross,r.currency),money(r.annual_ctc,r.currency),date(r.from_date)]))+
                '<br>'+panel('Payroll profile',table(d.payroll,['Payment','PF','ESIC','TDS'],r=>[link(r.url,r.payment_mode||'Review'),...[r.pf_applicable,r.esi_applicable,r.tds_applicable].map(v=>v?'Enabled':'Off')]))+
                '<br>'+panel('Salary slips',table(d.slips,['Period','Gross','Deductions','Net pay','Status'],r=>[link(r.url,date(r.start_date)+' – '+date(r.end_date)),...[r.gross_pay,r.total_deduction,r.net_pay].map(n=>money(n,r.currency)),esc(r.status)]));
        }else if(tab==='Documents'){
            body=panel('Employee documents · all dates',table(d.documents,['Document','Attachment','Verification','Expiry'],r=>[link(empUrl,r.kind),r.attached?'Attached':'Missing',esc(r.status),date(r.expires)]))+
                '<br>'+panel('Joining and letters',timeline(d.records.filter(r=>['Letters','Joining','Exit & clearance'].includes(r.section))));
        }else body=panel('HR history · all dates',timeline(d.records));
        out.html(`<div class="identity flexline"><div class="flexline" style="flex:1;min-width:0;justify-content:start">
            <div class="avatar360">${esc(e.employee_name.split(/\s+/).slice(0,2).map(s=>s[0]).join(''))}</div>
            <div style="min-width:0"><div class="name360">${esc(e.employee_name)}</div><div class="caption">${esc([e.name,e.designation,e.company].filter(Boolean).join(' · '))}</div></div>
            ${tag(e.status,e.status!=='Active')}</div><a class="btn btn-default" href="${esc(empUrl)}">Open employee</a></div>
            <div class="tabs360">${tabs.map(k=>`<button data-tab="${k}" aria-pressed="${k===tab}">${k}</button>`).join('')}</div>${body}`);
    }
    async function load(){
        const seq=++ticket, employee=frappe.get_route()[1], month=root.find('.month').val();
        data=null;
        out.html('<br>'+caption(!employee?'Select an employee to view their profile.':!month?'Select a month.':'Loading profile…'));
        if (!employee || !month) return;
        try {
            const response=await frappe.call({method:'sr_hrms.services.employee_360.profile',type:'GET',args:{employee,month}});
            if(seq!==ticket)return;
            data=response.message;
            render();
        } catch(e) {
            if(seq===ticket)out.html('<br>'+caption('Unable to open this profile. Check access or retry.'));
        }
    }
    root.on('click','[data-tab]',function(){tab=this.dataset.tab;render();})
        .on('click','[data-setup]',function(){
            const check=data.checks[this.dataset.setup];
            if(check.can_assign)return assign(check);
            frappe.set_route('List',check.doctype,{employee:data.employee.name});
        })
        .on('change','.month',load).on('click','.reload360',load);
    wrapper.show360=async()=>{
        ++ticket;
        data=null;
        out.empty();
        tab='Overview';
        setting=true;
        try{await picker.set_value(frappe.get_route()[1]||'');}finally{setting=false;}
        await load();
    };
};
frappe.pages['employee-360'].on_page_show = wrapper => wrapper.show360();
