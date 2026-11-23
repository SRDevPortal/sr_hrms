frappe.pages['absence-hro'].on_page_load = function(wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __('Absence'), single_column: true});
    const body = $('<div class="absence-hro-workspace"></div>').appendTo(page.main);
    const esc = frappe.utils.escape_html;
    const api = 'sr_hrms.api.absence.';
    let form, config;
    let offset=0, historyId=0, queueFilters={}, activeView;
    const statusClass = status => ({'Approved':'is-approved','Pending Approval':'is-pending','Rejected':'is-rejected','Cancelled':'is-other','Draft':'is-other'}[status] || 'is-other');
    function switchView(view) {
        activeView=view;
        body.find('.absence-hro-compose').prop('hidden',view!=='new');
        body.find('.absence-hro-history').prop('hidden',view!=='requests');
        body.find('.absence-hro-tabs [data-view]').each(function() {
            const selected=this.dataset.view===view;
            $(this).toggleClass('is-active',selected).attr('aria-selected',String(selected)).attr('tabindex',selected?0:-1);
        });
    }
    body.on('click','[data-view]',function(){switchView(this.dataset.view);});
    body.on('keydown','.absence-hro-tabs [data-view]',function(event){
        if(!['ArrowLeft','ArrowRight'].includes(event.key))return;
        event.preventDefault();const next=this.dataset.view==='requests'?'new':'requests';switchView(next);
        body.find('.absence-hro-tabs [data-view="'+next+'"]').trigger('focus');
    });
    async function history() {
        const id=++historyId;
        const {message: result} = await frappe.call({method:api+'request_page',args:{...queueFilters,start:offset,page_length:25}});
        if(id!==historyId)return;
        const rows=result.rows;
        const target=body.find('.absence-hro-history');
        body.find('.absence-tab-count').text(result.total);
        target.html(`<div class="absence-hro-history-heading"><div><span class="absence-hro-eyebrow">${config.manager?'TEAM REQUESTS':'YOUR REQUESTS'}</span><h3>${config.manager?'Review requests':'Request history'}</h3><p>${config.manager?'Review dates and reasons, then approve or request a change.':'Follow your requests and check their latest status.'}</p></div><span class="absence-hro-count" role="status">${result.total?offset+1:0}-${offset+rows.length} of ${result.total}</span></div><div class="absence-filter-bar"><div class="absence-queue-filters"></div><div class="absence-filter-actions"></div></div><div class="absence-table-scroll"><table class="table"><thead><tr><th>Employee</th><th>Request</th><th>Dates</th><th>Status</th><th>Submitted</th><th class="absence-action-heading">Actions</th></tr></thead><tbody>${rows.map((r,i)=>`<tr><td><div class="absence-employee"><span class="absence-avatar" aria-hidden="true">${esc((r.employee_name||r.employee||'?').trim().slice(0,1).toUpperCase())}</span><div><strong>${esc(r.employee_name||r.employee)}</strong><small>${esc(r.employee)}</small></div></div></td><td><strong class="absence-category">${esc(r.category)}</strong><p class="absence-reason" title="${esc(r.reason||'')}">${esc(r.reason||'No reason provided')}</p></td><td class="absence-dates">${esc(frappe.datetime.str_to_user(r.from_date))}${r.from_date===r.to_date?'<small>Single day</small>':`<small>to ${esc(frappe.datetime.str_to_user(r.to_date))}</small>`}</td><td><span class="absence-hro-status ${statusClass(r.status)}">${esc(r.status)}</span></td><td class="absence-age">${Number(r.age_days)===0?'Today':Number(r.age_days)+'d ago'}</td><td><div class="absence-row-actions"><a class="btn btn-default btn-sm" href="/app/${frappe.router.slug(r.doctype)}/${encodeURIComponent(r.name)}">View</a>${config.manager && r.status==='Pending Approval' ? `<button class="btn btn-sm btn-primary" data-review="approve" data-index="${i}">Approve</button><button class="btn btn-sm btn-default absence-reject" data-review="reject" data-index="${i}">Reject</button>` : ''}</div></td></tr>`).join('') || '<tr><td colspan="6"><div class="absence-hro-empty"><span class="absence-empty-symbol" aria-hidden="true">&#10003;</span><h4>No requests here</h4><p>Try different filters, or create a new request.</p><button class="btn btn-default" data-view="new">New request</button></div></td></tr>'}</tbody></table></div><div class="absence-queue-paging"><span>Showing up to 25 requests per page</span><div><button class="btn btn-default btn-sm" data-page="previous" ${offset===0?'disabled':''}>Previous</button><button class="btn btn-default btn-sm" data-page="next" ${offset+rows.length>=result.total?'disabled':''}>Next</button></div></div>`);
        const filters=new frappe.ui.FieldGroup({body:target.find('.absence-queue-filters'),fields:[
            {fieldname:'status',label:'Status',fieldtype:'Select',options:['','Draft','Pending Approval','Approved','Rejected','Cancelled'],default:queueFilters.status||''},
            ...(config.manager?[{fieldtype:'Column Break'},{fieldname:'employee',label:'Employee',fieldtype:'Link',options:'Employee',default:queueFilters.employee||'',get_query:()=>({query:'sr_hrms.api.employee_search.search'})}]:[]),
            {fieldtype:'Column Break'},
            {fieldname:'from_date',label:'From date',fieldtype:'Date',default:queueFilters.from_date},
            {fieldtype:'Column Break'},
            {fieldname:'to_date',label:'To date',fieldtype:'Date',default:queueFilters.to_date}
        ]});filters.make();
        $('<button class="btn btn-primary">Apply filters</button>').appendTo(target.find('.absence-filter-actions')).on('click',()=>{queueFilters=filters.get_values()||{};offset=0;history();});
        $('<button class="btn btn-default">Reset</button>').appendTo(target.find('.absence-filter-actions')).on('click',()=>{queueFilters={};offset=0;history();});
        target.find('[data-page]').on('click',function(){offset=Math.max(0,offset+(this.dataset.page==='next'?25:-25));history();});
        target.find('[data-review]').on('click', function() {
            const row=rows[Number(this.dataset.index)], action=this.dataset.review;
            frappe.prompt({fieldname:'reason',label:'Review notes',fieldtype:'Small Text',reqd:action==='reject'},async values=>{
                await frappe.call({method:api+'review',args:{doctype:row.doctype,name:row.name,action,reason:values.reason},freeze:true});
                offset=0;await history();
            },__('Review request'));
        });
    }
    async function load() {
        config=(await frappe.call(api+'options')).message;
        body.html(`<header class="absence-hro-heading"><div><span>TIME OFF & FLEXIBLE WORK</span><h2>${config.manager?'Absence & requests':'Your time off, organised'}</h2><p>${config.manager?'Manage team requests and record leave or work arrangements in one place.':'Request time off or a work arrangement, then follow its approval.'}</p></div><button class="btn btn-primary absence-new-button" data-view="new"><span aria-hidden="true">+</span> New request</button></header><div class="absence-hro-tabs" role="tablist" aria-label="Absence workspace"><button id="absence-tab-requests" role="tab" aria-controls="absence-panel-requests" data-view="requests">${config.manager?'Requests':'My requests'} <span class="absence-tab-count">...</span></button><button id="absence-tab-new" role="tab" aria-controls="absence-panel-new" data-view="new">New request</button></div><div id="absence-panel-new" role="tabpanel" aria-labelledby="absence-tab-new" class="absence-hro-compose"><section class="absence-hro-card absence-hro-new-request"><div class="absence-hro-form-heading"><span class="absence-hro-step" aria-hidden="true">+</span><div><h3>Create a request</h3><p>Select an employee, request type and dates.</p></div></div><div class="absence-hro-form"></div><div class="absence-hro-actions"></div><p class="absence-form-footnote">Review your dates before submitting. The status will appear in Requests.</p></section><aside class="absence-hro-help"><span class="absence-hro-eyebrow">QUICK GUIDE</span><h3>Choose the right request</h3><div><strong>Leave</strong><p>Choose a paid, unpaid or comp-off leave type. Use separate requests for paid and unpaid days.</p></div><div><strong>Work arrangements</strong><p>Choose an enabled category such as WFH and explain the arrangement.</p></div><details><summary>Using comp-off?</summary><p>Select Comp-off leave. Your available balance and next expiry appear below the leave type.</p></details><div class="absence-hro-help-note">${config.manager?'Use Send for approval to create a pending request, or Mark directly as HR to record an approved absence.':'HR reviews your request. Check My requests for the decision.'}</div></aside></div><section id="absence-panel-requests" role="tabpanel" aria-labelledby="absence-tab-requests" class="absence-hro-card absence-hro-history"><div class="absence-loading" role="status">Loading requests...</div></section>`);
        switchView(activeView || (config.manager?'requests':'new'));
        const fields=[
            {fieldname:'employee',label:'Employee',fieldtype:'Select',options:config.manager ? [{value:'',label:'Select employee'},...config.employees.map(e=>({value:e.name,label:e.full_name+(e.employee_code?' ('+e.employee_code+')':'')}))] : [{value:config.employee,label:config.employee_name}],reqd:1,default:config.employee,change:()=>update()},
            {fieldname:'category_column',fieldtype:'Column Break'},
            {fieldname:'category',label:'Request type',fieldtype:'Select',options:[{value:'',label:'Select request type'},...config.categories.map(r=>({value:r.label,label:r.label}))],reqd:1,change:()=>update()},
            {fieldname:'leave_type',label:'Leave type',fieldtype:'Select',options:[{value:'',label:'Select leave type'},...config.leave_types.map(t=>({value:t.name,label:t.name===config.comp_off_leave_type?'Comp-off leave':(t.is_leave_without_pay?'Unpaid leave - ':'Paid leave - ')+t.leave_type_name}))],hidden:1,change:()=>update()},
            {fieldname:'comp_off_info',fieldtype:'HTML'},
            {fieldname:'leave_split_info',fieldtype:'HTML'},
            {fieldname:'dates',fieldtype:'Section Break'},
            {fieldname:'from_date',label:'From date',placeholder:'Select start date',fieldtype:'Date',default:frappe.datetime.get_today(),reqd:1,change:()=>update()},
            {fieldname:'date_column',fieldtype:'Column Break'},
            {fieldname:'to_date',label:'To date',placeholder:'Select end date',description:'For one day, use the same start and end date.',fieldtype:'Date',default:frappe.datetime.get_today(),reqd:1,change:()=>update()},
            {fieldname:'details_section',fieldtype:'Section Break'},
            {fieldname:'half_day',label:'Half day',fieldtype:'Check',change:()=>update()},
            {fieldname:'half_day_date',fieldtype:'Data',hidden:1},
            {fieldname:'reason',label:'Reason',placeholder:'For example: Personal appointment in the afternoon.',fieldtype:'Small Text',reqd:1},
            {fieldname:'supporting_document',label:'Attachment (optional)',fieldtype:'Attach'}
        ];
        form=new frappe.ui.FieldGroup({fields,body:body.find('.absence-hro-form')}); form.make();
        let balanceRequest=0;
        let canSubmit=false;
        function gate(allowed,message='') {
            canSubmit=allowed;
            body.find('.absence-hro-actions button').prop('disabled',!allowed);
            body.find('.absence-hro-submit-help').remove();
            if(message)$('<p class="absence-hro-submit-help" role="status"></p>').text(message).insertBefore(body.find('.absence-hro-actions'));
        }
        function update() {
            if (!form) return;
            const halfSelected=!!form.get_value('half_day');
            const startDate=form.get_value('from_date');
            if(halfSelected && startDate) {
                form.fields_dict.half_day_date.set_value(startDate);
                if(form.get_value('to_date')!==startDate){form.fields_dict.to_date.set_value(startDate);return;}
            }
            form.fields_dict.to_date.df.read_only=halfSelected;
            form.fields_dict.to_date.refresh();
            const row=config.categories.find(r=>r.label===form.get_value('category'));
            const leave=row?.behavior==='Leave';
            gate(!!row && !leave,leave?'Select leave type and dates to check your balance.':'');
            if (!config.categories.length) {
                gate(false, config.manager
                    ? 'No absence categories are enabled. Use Configure categories to enable a Leave category before employees can submit requests.'
                    : 'Absence requests are not configured yet. Ask HR to enable the request categories.');
            }
            form.fields_dict.leave_type.df.hidden=!leave;form.fields_dict.leave_type.df.reqd=leave;form.fields_dict.leave_type.refresh();
            const requestId=++balanceRequest;
            const info=form.fields_dict.comp_off_info.$wrapper;
            info.empty();
            if(leave && form.get_value('leave_type')===config.comp_off_leave_type && form.get_value('employee')) {
                info.html('<div class="absence-hro-balance">Loading comp-off balance...</div>');
                frappe.call({method:api+'comp_off_balance',args:{employee:form.get_value('employee'),as_of_date:form.get_value('from_date')}}).then(({message:b})=>{
                    if(requestId!==balanceRequest)return;
                    info.html(`<div class="absence-hro-balance"><strong>${esc(String(b.balance))} day(s) available</strong><p>${b.next_expiry?'Next expiry: '+esc(frappe.datetime.str_to_user(b.next_expiry)):'No unexpired credits'} | Balance on selected start date</p><small>Oldest eligible credit is used first. HR approval is required.</small></div>`);
                }).catch(()=>{if(requestId===balanceRequest)info.text('Could not load balance. Please retry.');});
            }
            const preview=form.fields_dict.leave_split_info.$wrapper;
            preview.empty();
            if(leave && form.get_value('leave_type') && form.get_value('employee') && form.get_value('from_date') && form.get_value('to_date')) {
                const args={};['employee','leave_type','from_date','to_date','half_day','half_day_date'].forEach(k=>args[k]=form.get_value(k));
                if(args.from_date>args.to_date){
                    gate(false,'End date must be on or after the start date.');
                    return;
                }
                gate(false,'Checking available days...');
                if(args.half_day && !args.half_day_date){gate(false,'Select the From date.');return;}
                frappe.call({method:api+'leave_preview',args}).then(({message:b})=>{
                    if(requestId!==balanceRequest)return;
                    gate(b.eligible && b.total>0,b.eligible?'':'Not enough available days for these dates. Reduce the request or apply separately for unpaid leave.');
                    preview.html(`<div class="absence-hro-balance"><strong>${b.unpaid?esc(String(b.unpaid))+' unpaid day(s)':esc(String(b.paid))+' paid day(s) requested'}</strong><p>${b.unpaid?'These days reduce salary; your paid balance is not used.':esc(String(b.available))+' paid day(s) available. Extra days require a separate unpaid request.'}</p></div>`);
                }).catch(()=>{if(requestId===balanceRequest)gate(false,'Check the selected dates and try again.');});
            }
            const selectedType=config.leave_types.find(t=>t.name===form.get_value('leave_type'));
            const half=!!row?.half_day && (!leave || !selectedType || !!selectedType.allow_half_day);
            form.fields_dict.half_day.df.hidden=false;form.fields_dict.half_day.df.read_only=!half;form.fields_dict.half_day.df.description=half?'Half day applies to the From date. To date stays the same.':row?'This category allows full days only.':'Choose a request category to enable half day.';form.fields_dict.half_day.refresh();
            if(!half && form.get_value('half_day'))form.fields_dict.half_day.set_value(0);
            const selectedHalf=half && !!form.get_value('half_day');
            form.fields_dict.half_day_date.df.hidden=true;form.fields_dict.half_day_date.df.reqd=false;form.fields_dict.half_day_date.refresh();
        }
        async function submit(direct) {
            if(!canSubmit)return;
            const values=form.get_values();if(!values)return;
            values.category=config.categories.find(r=>r.label===values.category)?.name;
            const response=await frappe.call({method:api+'submit',args:{...values,direct},freeze:true});
            frappe.msgprint(direct ? __('Absence approved by HR.') : __('Request sent to HR for approval.'));
            await history();
            switchView('requests');
        }
        $('<button class="btn btn-primary"></button>').text(config.manager?'Send for approval':'Send request to HR').appendTo(body.find('.absence-hro-actions')).on('click',()=>submit(0));
        if(config.manager) {
            $('<button class="btn btn-default" style="margin-left:10px">Mark directly as HR</button>').appendTo(body.find('.absence-hro-actions')).on('click',()=>submit(1));
            page.add_inner_button(__('Configure categories'),()=>frappe.set_route('Form','Absence Settings'));
        }
        update();
        offset=0;queueFilters={};

        await history();
    }
    wrapper.load_absence=load;
};
frappe.pages['absence-hro'].on_page_show = wrapper => wrapper.load_absence();
